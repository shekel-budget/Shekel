"""The item his one-time expenses come out of stays what it must be (step#6129).

:mod:`app.services.unplanned_expense` says what that is: an expense, in every paycheck, on a
checking account, whose money left over goes back or carries over; and the only one at a time.
Graded through the doors that change such an item: its edit form, the words under its name on
the Recurring page, and Unarchive.  Nothing sets one up yet, so each case writes the fact on
an ordinary expense.
"""

import re
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import LeftoverAnswerEnum, RecurrenceUnitEnum, TxnTypeEnum
from app.extensions import db
from app.models.transaction_template import TransactionTemplate
from app.services.definition_accounts import accounts_of
from app.services.recurrence import recurrence_spec
from app.utils.dates import display_today
from tests._definition_edits import as_flashed, post_edit, save_edit
from tests._definition_price import newest_price
from tests._test_helpers import (
    create_account_of_type,
    generate_row_of,
    make_expense_template,
)

_SAYS = "'Unplanned' is the money you set aside for one-time expenses, so "


def _set_aside(seed_user, period, *, name="Unplanned"):
    """$350.00 in every paycheck for one-time expenses, its row in *period* there, committed."""
    item = make_expense_template(
        db.session, seed_user, amount="350.00", name=name,
        category_key="Groceries", is_envelope=True,
    )
    item.takes_one_time_expenses = True
    generate_row_of(item, period)
    db.session.commit()
    return item


def _answer(member):
    """The ``ref.leftover_answers`` id of *member*, as a form posts it."""
    return str(ref_cache.leftover_answer_id(member))


def _held(item_id):
    """What the item is as stored: every part a refused save would have changed."""
    db.session.expire_all()
    item = db.session.get(TransactionTemplate, item_id)
    return (
        item.name, item.is_income, item.leftover_setting,
        recurrence_spec(item.recurrence_rule), accounts_of(item), newest_price(item),
    )


class TestItsEditForm:
    """A save that would make it something else is refused whole, with one sentence."""

    @pytest.mark.parametrize(("typed", "says"), [
        pytest.param(
            lambda: {
                "transaction_type_id": str(ref_cache.txn_type_id(TxnTypeEnum.INCOME)),
                "leftover_answer_id": _answer(LeftoverAnswerEnum.UNPAID_UNTIL_PAID),
            },
            "it has to be an expense.", id="income",
        ),
        pytest.param(
            lambda: {"leftover_answer_id": _answer(LeftoverAnswerEnum.UNPAID_UNTIL_PAID)},
            "money left over has to go back to checking or carry over. It can't be unpaid "
            "until paid.",
            id="a bill",
        ),
        pytest.param(
            lambda: {"interval_n": "2"},
            "it has to repeat every paycheck.", id="every other paycheck",
        ),
        pytest.param(
            lambda: {"max_per_month": "2"},
            "it has to repeat every paycheck.", id="two a month at most",
        ),
        pytest.param(
            lambda: {
                "recurrence_unit": str(
                    ref_cache.recurrence_unit_id(RecurrenceUnitEnum.MONTH),
                ),
                "fires_on_day": "1",
            },
            "it has to repeat every paycheck.", id="monthly",
        ),
    ])
    def test_is_refused(self, auth_client, seed_user, seed_periods_today, typed, says):
        """Nothing is saved, the new name typed beside it included, and the form says why."""
        item = _set_aside(seed_user, seed_periods_today[5])
        before = _held(item.id)

        page = post_edit(auth_client, item, name="Surprises", **typed())

        assert page.status_code == 200
        assert as_flashed(
            "'Surprises' is the money you set aside for one-time expenses, so " + says,
        ) in page.data
        assert _held(item.id) == before

    def test_a_bill_from_a_later_paycheck_is_refused(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The setting changed from paycheck 7 on, which no save before then would show."""
        item = _set_aside(seed_user, seed_periods_today[5])
        before = _held(item.id)

        page = post_edit(
            auth_client, item,
            leftover_answer_id=_answer(LeftoverAnswerEnum.UNPAID_UNTIL_PAID),
            leftover_start_period_id=str(seed_periods_today[7].id),
        )

        assert as_flashed(_SAYS + "money left over has to go back") in page.data
        assert _held(item.id) == before

    @pytest.mark.parametrize("kind", ["Savings", "Credit Card"])
    def test_another_kind_of_account_is_refused(
        self, auth_client, seed_user, seed_periods_today, kind,
    ):
        """It protects checking's balance, and no other's."""
        item = _set_aside(seed_user, seed_periods_today[5])
        other = create_account_of_type(
            seed_user, db.session, kind, "Other",
            observed_on=seed_periods_today[0].start_date,
        )
        db.session.commit()
        before = _held(item.id)

        page = post_edit(auth_client, item, account_id=str(other.id))

        assert as_flashed(_SAYS + "it has to be on a checking account.") in page.data
        assert _held(item.id) == before

    def test_its_amount_name_and_money_left_over_may_change(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """$300.00 from today, called Surprises, going back to checking: saved as any is."""
        item = _set_aside(seed_user, seed_periods_today[5])

        save_edit(
            auth_client, item, name="Surprises", amount="300.00",
            effective_from=display_today().isoformat(),
            leftover_answer_id=_answer(LeftoverAnswerEnum.BACK_TO_CHECKING),
        )

        assert _held(item.id)[0] == "Surprises"
        assert newest_price(item) == Decimal("300.00")
        assert item.takes_one_time_expenses is True

    def test_any_other_expense_may_be_anything(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Groceries, which takes no one-time expense, repeats every other paycheck."""
        item = _set_aside(seed_user, seed_periods_today[5], name="Groceries")
        item.takes_one_time_expenses = False
        db.session.commit()

        save_edit(auth_client, item, interval_n="2")

        assert recurrence_spec(item.recurrence_rule).interval_n == 2


def test_a_bill_is_refused_on_the_recurring_page_too(
    auth_client, seed_user, seed_periods_today,
):
    """Unpaid until paid, pressed under its name, leaves it carrying over and says why."""
    item = _set_aside(seed_user, seed_periods_today[5])
    before = _held(item.id)

    pressed = auth_client.post(
        f"/templates/{item.id}/leftover-answer",
        data={"leftover_answer_id": _answer(LeftoverAnswerEnum.UNPAID_UNTIL_PAID)},
        headers={"HX-Request": "true"},
    )

    (said,) = re.findall(
        r'<div class="toast-body">([^<]*)</div>', pressed.data.decode(),
    )
    assert as_flashed(_SAYS + "money left over has to go back").decode() in said
    assert _held(item.id) == before


class TestUnarchive:
    """One at a time, counting none he has archived."""

    def _archived_with_another(self, auth_client, seed_user, periods):
        """Unplanned archived by its button, then Surprises set up in its place."""
        first = _set_aside(seed_user, periods[5])
        auth_client.post(f"/templates/{first.id}/archive")
        return first, _set_aside(seed_user, periods[6], name="Surprises")

    def test_it_stays_archived_while_another_is_live(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The page names the one he has, and nothing of either changes."""
        first, _second = self._archived_with_another(
            auth_client, seed_user, seed_periods_today,
        )

        page = auth_client.post(
            f"/templates/{first.id}/unarchive", follow_redirects=True,
        )

        assert as_flashed(
            "You already set money aside for one-time expenses, as 'Surprises', and there "
            "can be only one at a time. Archive 'Surprises' first.",
        ) in page.data
        db.session.expire_all()
        assert first.is_active is False

    def test_it_comes_back_once_the_other_is_archived(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """And then the other is the one that stays archived."""
        first, second = self._archived_with_another(
            auth_client, seed_user, seed_periods_today,
        )
        auth_client.post(f"/templates/{second.id}/archive")

        page = auth_client.post(
            f"/templates/{first.id}/unarchive", follow_redirects=True,
        )

        assert as_flashed("Recurring transaction 'Unplanned' unarchived.") in page.data
        db.session.expire_all()
        assert (first.is_active, second.is_active) == (True, False)
