"""What a save that states an answer for money left over does to the item's rows (step#6530).

The recurring form has two days: "Amount effective from", which the account, the
schedule and the price hold from, and "Starting with", which the answer holds from.
Graded here: neither reaches a row the other names, and an answer that turns a row
from an envelope into a bill on a card, or back, dates it again, since a card counts a
bill from its date and an envelope never.

The card's cases hold today at Jan 22, in Jan 16's paycheck; the paydays are Jan 2,
Jan 16, Jan 30, Feb 13 and on.  Their card owed $100.00 on Jan 20, the day its balance
was last typed, so a bill dated by then is read as already in it.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import LeftoverAnswerEnum, RecurrenceUnitEnum
from app.extensions import db
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.balance_at import BalanceContext, balance_at
from app.services.one_off import place_row_of
from tests import _events
from tests._cards import add_savings
from tests._held_clock import held_at
from tests._test_helpers import (
    create_account_of_type,
    derived_span,
    generate_row_of,
    make_expense_template,
    make_income_template,
    resolved_amount,
    row_to_place,
)
from tests.test_routes._row_cards import placed_one_off, submit_row_card
from tests.test_routes.test_card_repeating_row_dated_when_it_came_on import (
    _dates,
    _edit,
    _set_up,
)

_OVER = LeftoverAnswerEnum.CARRIES_OVER
_BACK = LeftoverAnswerEnum.BACK_TO_CHECKING
_UNPAID = LeftoverAnswerEnum.UNPAID_UNTIL_PAID

#: The current paycheck's place in ``seed_periods_today``, and the later one the saves name.
_NOW, _LATER = 4, 7

_JAN_16 = date(2026, 1, 16)
_JAN_20 = date(2026, 1, 20)
_JAN_21 = date(2026, 1, 21)
_JAN_22 = date(2026, 1, 22)
_JAN_30 = date(2026, 1, 30)
_FEB_13 = date(2026, 2, 13)
_FEB_27 = date(2026, 2, 27)


def _id(answer):
    """Return the ``ref.leftover_answers`` id of *answer*, as a form posts it."""
    return str(ref_cache.leftover_answer_id(answer))


def _accounts(template, periods):
    """Return the name of the account the item's row in each of *periods* is on, read anew."""
    template_id, period_ids = template.id, [period.id for period in periods]
    db.session.expire_all()
    names = {
        row.pay_period_id: row.account.name
        for row in db.session.query(Transaction).filter_by(
            template_id=template_id, is_deleted=False,
        )
    }
    return [names[period_id] for period_id in period_ids]


class TestASaveStartsOnItsOwnDay:
    """A save from a later day, its answer the one the form was drawn with."""

    @pytest.mark.parametrize("make", [make_expense_template, make_income_template])
    def test_an_account_changed_from_a_later_day_leaves_the_rows_before_it(
        self, app, auth_client, seed_user, seed_periods_today, make,
    ):
        """The paychecks before it stay on Checking; from the one named on, Savings."""
        with app.app_context():
            template = make(db.session, seed_user, amount="600.00", name="Every paycheck")
            for period in seed_periods_today:
                generate_row_of(template, period)
            savings = add_savings(seed_user)
            db.session.commit()

            _edit(
                auth_client, template, account_id=str(savings.id), amount="650.00",
                effective_from=seed_periods_today[_LATER].start_date.isoformat(),
            )

            assert _accounts(
                template, seed_periods_today,
            ) == ["Checking"] * _LATER + ["Savings"] * 3

    def test_a_price_from_a_later_day_asks_nothing_of_a_row_typed_over_before_it(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """$700.00 typed next paycheck; $650.00 from two paychecks after that is saved."""
        with app.app_context():
            template = make_expense_template(
                db.session, seed_user, amount="600.00", name="Groceries",
                category_key="Groceries", is_envelope=True,
            )
            rows = [generate_row_of(template, period) for period in seed_periods_today]
            db.session.commit()
            typed_over = rows[_NOW + 1]
            assert submit_row_card(
                auth_client, typed_over, estimated_amount="700.00",
            ).status_code == 200

            # ``_edit`` expects the save, where the page that asks would answer 200.
            _edit(
                auth_client, template, amount="650.00",
                effective_from=seed_periods_today[_LATER].start_date.isoformat(),
            )

            db.session.expire_all()
            assert [
                (version.effective_date, version.amount)
                for version in template.amount_versions
            ][-1] == (seed_periods_today[_LATER].start_date, Decimal("650.00"))
            assert typed_over.estimated_amount == Decimal("700.00")


@pytest.fixture(name="card")
def _the_card(request, app, seed_user):
    """Today is Jan 22, and the card owed $100.00 on Jan 20."""
    request.getfixturevalue("seed_periods")
    with app.app_context(), held_at(_JAN_22):
        card = create_account_of_type(
            seed_user, db.session, "Credit Card", "Visa",
            anchor_balance=Decimal("-100.00"), observed_on=_JAN_20,
        )
        db.session.commit()
        yield card


def _groceries(auth_client, seed_user, card, answer=_OVER):
    """Return an item of $100.00 a paycheck on *card*, made by the Recurring form."""
    return _set_up(
        auth_client, seed_user, card, RecurrenceUnitEnum.PERIOD,
        leftover_answer_id=_id(answer),
    )


class TestAnAnswerDatesTheRowsItTurns:
    """On a card, a repeating envelope made a bill and a bill made an envelope."""

    #: Its first four rows as an envelope: due on their paydays, on the card from no day.
    _ENVELOPE = [(day, None) for day in (_JAN_16, _JAN_30, _FEB_13, _FEB_27)]
    #: And as a bill from Jan 22: the day already passed is today, the rest stand.
    _BILL = [(day, _JAN_22) for day in (_JAN_22, _JAN_30, _FEB_13, _FEB_27)]

    def test_a_save_of_both_dates_the_rows_and_moves_none_early(
        self, card, auth_client, seed_user, seed_periods,
    ):
        """A bill from this paycheck, and on Checking from Feb 13.

        Jan 16's and Jan 30's stay on the card, dated as bills there.  From Feb 13 on
        they are on Checking and on no card.
        """
        item = _groceries(auth_client, seed_user, card)
        assert _dates(item)[:4] == self._ENVELOPE

        _edit(
            auth_client, item, leftover_answer_id=_id(_UNPAID),
            leftover_start_period_id=str(seed_periods[1].id),
            account_id=str(seed_user["account"].id),
            effective_from=_FEB_13.isoformat(),
        )

        assert _accounts(item, seed_periods[1:5]) == ["Visa"] * 2 + ["Checking"] * 2
        assert _dates(item)[:4] == self._BILL[:2] + self._ENVELOPE[2:]

    def test_made_an_envelope_again_it_gets_its_own_day_back(
        self, card, auth_client, seed_user,
    ):
        """Jan 16, before the card moved it to Jan 22; the later days never moved."""
        item = _groceries(auth_client, seed_user, card)
        later = {"effective_from": _FEB_27.isoformat()}

        _edit(auth_client, item, leftover_answer_id=_id(_UNPAID), **later)
        turned = _dates(item)[:4]
        _edit(auth_client, item, leftover_answer_id=_id(_OVER), **later)

        assert turned == self._BILL
        assert _dates(item)[:4] == self._ENVELOPE

    def test_back_or_over_dates_nothing(self, card, auth_client, seed_user):
        """Both are envelopes, so no row turns and every day stands."""
        item = _groceries(auth_client, seed_user, card)

        _edit(auth_client, item, leftover_answer_id=_id(_BACK))

        assert _dates(item)[:4] == self._ENVELOPE

    def test_a_paid_row_keeps_its_day(
        self, card, auth_client, seed_user, seed_periods,
    ):
        """What was paid is due the day it was due."""
        item = _groceries(auth_client, seed_user, card)
        _events.paid(
            db.session.query(Transaction).filter_by(
                template_id=item.id, pay_period_id=seed_periods[1].id,
            ).one(), on=_JAN_22,
        )
        db.session.commit()

        _edit(auth_client, item, leftover_answer_id=_id(_UNPAID))

        assert _dates(item)[:4] == self._ENVELOPE[:1] + self._BILL[1:]

    def test_a_row_left_on_the_card_is_dated_there_once_its_item_has_moved_on(
        self, card, auth_client, seed_user, seed_periods,
    ):
        """The item is on Checking from Feb 13 by an earlier save; its first two rows are not."""
        item = _groceries(auth_client, seed_user, card)
        later = {"effective_from": _FEB_13.isoformat()}
        _edit(auth_client, item, account_id=str(seed_user["account"].id), **later)

        _edit(auth_client, item, leftover_answer_id=_id(_UNPAID), **later)

        assert _accounts(item, seed_periods[1:5]) == ["Visa"] * 2 + ["Checking"] * 2
        assert _dates(item)[:4] == self._BILL[:2] + self._ENVELOPE[2:]

    def test_an_envelope_moved_into_a_bills_paycheck_follows_it(
        self, card, auth_client, seed_user, seed_periods,
    ):
        """A bill from Jan 30 on, and Jan 16's row moved there: due Jan 30.

        No card counted it from Jan 16, so that day having passed does not say it
        was bought.
        """
        item = _groceries(auth_client, seed_user, card)
        _edit(
            auth_client, item, leftover_answer_id=_id(_UNPAID),
            leftover_start_period_id=str(seed_periods[2].id),
        )
        row = db.session.query(Transaction).filter_by(
            template_id=item.id, pay_period_id=seed_periods[1].id,
        ).one()
        assert row.due_date == _JAN_16

        assert submit_row_card(
            auth_client, row, pay_period_id=str(seed_periods[2].id),
        ).status_code == 200

        db.session.expire_all()
        assert (row.payday, row.due_date) == (_JAN_30, _JAN_30)


class TestAOneTimeItemOnACard:
    """An $80.00 envelope due Jan 16, and what its own card on the grid saves."""

    @pytest.fixture(name="groceries")
    def _groceries(self, card, seed_user, seed_periods):
        """The envelope, in Jan 16's paycheck, its item's only row."""
        row = placed_one_off(
            seed_user, seed_periods[1], is_envelope=True, amount="80.00",
            due_date=_JAN_16,
        )
        row.template.newest_account_id = row.account_id = card.id
        db.session.commit()
        return row

    @staticmethod
    def _owed(seed_user, card, day):
        """Return what *card* is expected to owe on *day*, read anew."""
        card_id = card.id
        db.session.expire_all()
        return -balance_at(
            db.session.get(Account, card_id),
            BalanceContext.build(seed_user["user"].id), day,
        )

    def test_made_a_bill_it_is_due_today_and_still_counted(
        self, card, groceries, auth_client, seed_user,
    ):
        """$100.00 owed and $80.00 still to come: $180.00 by Jan 30, before and after."""
        assert self._owed(seed_user, card, _JAN_30) == Decimal("180.00")

        assert submit_row_card(
            auth_client, groceries, leftover_answer_id=_id(_UNPAID),
        ).status_code == 200

        assert self._owed(seed_user, card, _JAN_30) == Decimal("180.00")
        assert (groceries.due_date, groceries.stated_due_date) == (_JAN_22, _JAN_22)

    def test_a_day_typed_in_the_same_save_stands(self, groceries, auth_client):
        """He says it was bought on Jan 21, so nothing says another day."""
        assert submit_row_card(
            auth_client, groceries, leftover_answer_id=_id(_UNPAID),
            due_date=_JAN_21.isoformat(),
        ).status_code == 200

        db.session.expire_all()
        assert (groceries.due_date, groceries.stated_due_date) == (_JAN_21, _JAN_21)

    def test_made_a_bill_and_moved_it_follows_its_new_paycheck(
        self, card, groceries, auth_client, seed_user, seed_periods,
    ):
        """Moved to Jan 30's in the same save: due Jan 30, $180.00 owed from then."""
        assert submit_row_card(
            auth_client, groceries, leftover_answer_id=_id(_UNPAID),
            pay_period_id=str(seed_periods[2].id),
        ).status_code == 200

        assert self._owed(seed_user, card, _JAN_30) == Decimal("180.00")
        assert (groceries.due_date, groceries.stated_due_date) == (_JAN_30, None)

    def test_two_may_be_due_the_same_day(
        self, card, groceries, auth_client, seed_user, seed_periods,
    ):
        """Made bills today, Jan 22, Jan 2's $30.00 and Jan 16's $80.00 are each due today.

        The card owes 100.00 + 30.00 + 80.00 = $210.00 by Jan 30.
        """
        earlier = place_row_of(
            groceries.template, derived_span(seed_periods[0]), row_to_place("30.00"),
            scenario_id=seed_user["scenario"].id,
        )
        db.session.commit()

        answer = submit_row_card(auth_client, earlier, leftover_answer_id=_id(_UNPAID))

        assert answer.status_code == 200, answer.data[:400]
        assert self._owed(seed_user, card, _JAN_30) == Decimal("210.00")
        assert [
            (row.tracks_purchases, row.due_date, resolved_amount(row))
            for row in (earlier, groceries)
        ] == [(False, _JAN_22, Decimal("30.00")), (False, _JAN_22, Decimal("80.00"))]
