"""
Shekel Budget App -- what a repeat added to an item, or taken off one, does to its days

Plan step **balance step#6536**, its task#6888.  A one-time item nobody gave a day is known
by its paycheck, and a repeating one by its dates.  So a repeat added to an item gives each
row it already holds the day it was showing, and a repeat taken off a transfer lets the
paydays it gave go, so a later move takes them along.  The day a row shows is the same
before and after either save.

Paydays are Jan 2, Jan 16, Jan 30, Feb 13 and Feb 27; a case's clock is its fixture's.
Every save posts what its form renders.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import (
    CardPaymentModeEnum,
    PeriodPlacementEnum,
    RecurrenceUnitEnum,
    StatusEnum,
)
from app.extensions import db
from app.models.card_payment_settings import CardPaymentSettings
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import (
    card_payoff,
    definition_edit,
    template_amount_service,
    transfer_service,
)
from app.services.balance_at import BalanceContext
from tests._test_helpers import clear_the_schedule, transfer_amount
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _placement, _saved
from tests.test_routes.test_card_repeating_row_moved import _reads
from tests.test_routes.test_card_row_moved import _move, _save_row, _save_transfer
from tests.test_routes.test_card_row_with_no_date import (
    _add_bill,
    _add_extra_payment,
    _held_at,
)
from tests.test_routes.test_recurrence_clear import (
    _recurring_transfer_template,
    _savings_account,
)
from tests.test_services.test_card_payment_follows_what_is_owed import (
    _balances,
    _payoff,
    _true_up,
)
from tests.test_services.test_card_payment_price import _card

_JAN_16 = date(2026, 1, 16)
_JAN_30 = date(2026, 1, 30)
_FEB_5 = date(2026, 2, 5)
_FEB_13 = date(2026, 2, 13)
_FEB_14 = date(2026, 2, 14)
_FEB_16 = date(2026, 2, 16)
_FEB_18 = date(2026, 2, 18)
_FEB_20 = date(2026, 2, 20)
_FEB_26 = date(2026, 2, 26)
_FEB_27 = date(2026, 2, 27)


@pytest.fixture(name="on_feb_14")
def _on_feb_14():
    """Today is Feb 14, inside Feb 13's paycheck."""
    with _held_at(_FEB_14):
        yield


@pytest.fixture(name="on_feb_20")
def _on_feb_20():
    """Today is Feb 20, inside Feb 13's paycheck."""
    with _held_at(_FEB_20):
        yield


def _added(kind, client, seed_user, period):
    """A *kind* added to *period* with no date, through its own form: ``(row, save)``."""
    if kind == "bill":
        return _add_bill(client, seed_user, seed_user["account"], period), _save_row
    savings = _savings_account(seed_user)
    return _add_extra_payment(client, seed_user, savings, period), _save_transfer


def _made_monthly(client, template, first):
    """Save *template* as repeating every month from *first*, funded where each falls."""
    _saved(
        client, template,
        recurrence_unit=str(ref_cache.recurrence_unit_id(RecurrenceUnitEnum.MONTH)),
        recurrence_placement=_placement(PeriodPlacementEnum.CONTAINING_DATE),
        interval_n="1", starts_on=first.isoformat(),
    )


def _line(template):
    """``(date, place)`` of each live row of *template*, by date."""
    if isinstance(template, TransferTemplate):
        rows = db.session.query(Transfer).filter_by(transfer_template_id=template.id)
    else:
        rows = db.session.query(Transaction).filter_by(template_id=template.id)
    return sorted((row.occurs_on, row.place_in_line) for row in rows if not row.is_deleted)


def _held(row):
    """What *row* holds and shows, read back: the day given, its occurrence, the day due."""
    db.session.refresh(row)
    return row.stated_due_date, row.occurs_on, row.due_date


@pytest.mark.parametrize("kind", ["bill", "transfer"])
class TestARepeatAdded:
    """A one-time item given no day, made to repeat every month."""

    @pytest.mark.usefixtures("on_feb_14")
    def test_a_paid_one_does_not_cost_the_item_a_later_date_in_its_paycheck(
        self, auth_client, seed_user, seed_periods, kind,
    ):
        """Paid in Feb 13's paycheck and made to repeat from Feb 26: Feb 26 is planned too.

        The paid row answers Feb 13, the day it showed.  Answering nothing it would hold
        the whole paycheck, and Feb 26's would never be written.
        """
        row, save = _added(kind, auth_client, seed_user, seed_periods[3])
        response = save(
            auth_client, row, status_id=str(ref_cache.status_id(StatusEnum.DONE)),
        )
        assert response.status_code == 200, response.data[:400]
        assert _held(row) == (None, None, _FEB_13)

        _made_monthly(auth_client, row.template, _FEB_26)

        assert _held(row) == (_FEB_13, _FEB_13, _FEB_13)
        planned = db.session.query(type(row)).filter_by(
            pay_period_id=seed_periods[3].id, occurs_on=_FEB_26,
        ).one()
        assert planned.id != row.id
        assert planned.status_id == ref_cache.status_id(StatusEnum.PROJECTED)

    @pytest.mark.usefixtures("on_feb_14")
    def test_a_planned_one_the_repeat_names_is_that_dates_row(
        self, auth_client, seed_user, seed_periods, kind,
    ):
        """Waiting in Feb 27's paycheck, repeating from Feb 27: one row, and the same one."""
        row, _save = _added(kind, auth_client, seed_user, seed_periods[4])
        assert _held(row) == (None, None, _FEB_27)

        _made_monthly(auth_client, row.template, _FEB_27)

        assert _held(row) == (_FEB_27, _FEB_27, _FEB_27)
        assert row.first_due_on == _FEB_27
        assert db.session.query(type(row)).filter_by(
            pay_period_id=seed_periods[4].id, name=row.name,
        ).count() == 1


@pytest.mark.parametrize("kind", ["bill", "transfer"])
class TestARepeatTakesItIntoItsLine:
    """The day it showed is a date of the repeat's, so it is that date's row (step#5216)."""

    @pytest.mark.usefixtures("on_feb_14")
    def test_a_later_change_of_the_day_takes_it_along(
        self, auth_client, seed_user, seed_periods, kind,
    ):
        """Waiting on Feb 27, monthly from there, then "Starts on" set to Feb 26.

        It holds the repeat's first place, so it becomes Feb 26's.  Holding none it would
        stay on Feb 27, off the schedule, and Feb 26's would be planned beside it: two owed
        for one.  The seeded paychecks end May 21.
        """
        row, _save = _added(kind, auth_client, seed_user, seed_periods[4])
        price = Decimal("100.00") if kind == "bill" else Decimal("200.00")
        _made_monthly(auth_client, row.template, _FEB_27)
        assert _line(row.template) == [
            (_FEB_27, 1), (date(2026, 3, 27), 2), (date(2026, 4, 27), 3),
        ]

        _saved(auth_client, row.template, starts_on=_FEB_26.isoformat(), repeats_on="")

        assert _held(row) == (_FEB_26, _FEB_26, _FEB_26)
        assert row.place_in_line == 1
        assert _line(row.template) == [
            (_FEB_26, 1), (date(2026, 3, 26), 2), (date(2026, 4, 26), 3),
        ]
        assert _reads(row, _FEB_14) == price

    @pytest.mark.usefixtures("on_feb_14")
    def test_one_on_no_date_of_the_repeats_is_left_out_of_it(
        self, auth_client, seed_user, seed_periods, kind,
    ):
        """Waiting on Feb 13, monthly from Feb 26: a bill of its own, and Feb 26's is planned."""
        row, _save = _added(kind, auth_client, seed_user, seed_periods[3])
        row.notes = "Kept for its note"
        db.session.commit()

        _made_monthly(auth_client, row.template, _FEB_26)

        assert _held(row) == (_FEB_13, _FEB_13, _FEB_13)
        assert _line(row.template) == [
            (_FEB_13, None), (_FEB_26, 1), (date(2026, 3, 26), 2), (date(2026, 4, 26), 3),
        ]


class TestARepeatAddedToABillOnTheCard:
    """The day a bill was added to its card is kept, and is the day it shows."""

    @pytest.mark.usefixtures("on_feb_20")
    def test_what_a_true_up_already_holds_is_not_counted_again(
        self, auth_client, seed_user, seed_periods,
    ):
        """$100 added Feb 16, the card trued up to $100 on Feb 18, made to repeat Feb 20.

        Due Feb 16, so the true-up holds it: on Feb 27 the payoff pays the $100.00 owed,
        and checking holds 1,000 - 100 = $900.00.  Dated Feb 20, the day of the save, it
        would be owed on top: $200.00 paid and $800.00 left.
        """
        card = _card(seed_user)
        _payoff(seed_user, card)
        row = _add_bill(auth_client, seed_user, card, seed_periods[3])
        row.on_card_from = _FEB_16
        db.session.commit()
        _true_up(card, "100.00", _FEB_18)
        assert _held(row) == (None, None, _FEB_16)

        _made_monthly(auth_client, row.template, _FEB_16)

        assert _held(row) == (_FEB_16, _FEB_16, _FEB_16)
        assert row.on_card_from == _FEB_16
        assert _balances(seed_user, card, _FEB_20, _FEB_27) == (
            Decimal("900.00"), Decimal("0.00"),
        )


@pytest.mark.parametrize("kind", ["bill", "transfer"])
class TestEveryRowTheRepeatFinds:
    """Each takes the day it shows, whatever its state, and keeps what it already holds."""

    @staticmethod
    def _rows(kind, client, seed_user, seed_periods, count):
        """One item's rows in the first *count* paychecks, none given a day; and the act."""
        first, _save = _added(kind, client, seed_user, seed_periods[0])
        columns = {
            column.key: getattr(first, column.key)
            for column in db.inspect(type(first)).column_attrs
            if column.key not in ("id", "pay_period_id", "created_at", "updated_at")
        }
        rows = [first] + [
            type(first)(**columns, pay_period_id=period.id)
            for period in seed_periods[1:count]
        ]
        db.session.add_all(rows)
        db.session.commit()
        act = (
            definition_edit.date_rows_of_a_new_repeat if kind == "bill"
            else transfer_service.date_transfers_of_a_new_repeat
        )
        return rows, act

    @pytest.mark.usefixtures("on_feb_14")
    def test_whatever_its_state(self, auth_client, seed_user, seed_periods, kind):
        """Deleted, cancelled, changed by hand, dated with no occurrence, and answering one."""
        rows, act = self._rows(kind, auth_client, seed_user, seed_periods, 5)
        deleted, cancelled, by_hand, dated, answering = rows
        deleted.is_deleted = True
        cancelled.status_id = ref_cache.status_id(StatusEnum.CANCELLED)
        by_hand.is_override = True
        dated.stated_due_date = _FEB_20
        answering.occurs_on = _FEB_26
        db.session.commit()

        act(rows[0].template)
        db.session.commit()

        assert [_held(row) for row in rows] == [
            (date(2026, 1, 2), date(2026, 1, 2), date(2026, 1, 2)),
            (_JAN_16, _JAN_16, _JAN_16),
            (_JAN_30, _JAN_30, _JAN_30),
            (_FEB_20, _FEB_20, _FEB_20),
            (_FEB_27, _FEB_26, _FEB_27),
        ]

    @pytest.mark.usefixtures("on_feb_14")
    @pytest.mark.parametrize("is_deleted", [False, True])
    def test_a_day_another_row_answers(
        self, auth_client, seed_user, seed_periods, kind, is_deleted,
    ):
        """Dated Feb 5 beside a row answering Feb 5: it keeps its paycheck instead.

        The occurrence index holds one live row to a day.  A deleted row is outside it,
        and answers the day too, so it keeps no paycheck from the schedule.
        """
        rows, act = self._rows(kind, auth_client, seed_user, seed_periods, 2)
        dated, answering = rows
        dated.stated_due_date = _FEB_5
        dated.is_deleted = is_deleted
        answering.stated_due_date = answering.occurs_on = _FEB_5
        db.session.commit()

        act(dated.template)
        db.session.commit()

        assert _held(dated) == (_FEB_5, _FEB_5 if is_deleted else None, _FEB_5)
        assert _held(answering) == (_FEB_5, _FEB_5, _FEB_5)


class TestARepeatRemoved:
    """A transfer sent every payday that stops repeating; a bill's form refuses to."""

    @staticmethod
    def _every_payday(seed_user):
        """$50.00 to savings on every payday."""
        return _recurring_transfer_template(seed_user, _savings_account(seed_user))

    @staticmethod
    def _on(template, day):
        """*template*'s transfer due *day*."""
        return db.session.query(Transfer).filter_by(
            transfer_template_id=template.id, stated_due_date=day,
        ).one()

    @pytest.mark.usefixtures("on_feb_14")
    def test_one_due_on_its_payday_follows_a_later_move(
        self, auth_client, seed_user, seed_periods,
    ):
        """Feb 13's is left for its note, and moves to Feb 27's at Feb 27's price."""
        template = self._every_payday(seed_user)
        template_amount_service.set_amount(
            template, Decimal("60.00"), effective_on=_FEB_27,
        )
        kept = self._on(template, _FEB_13)
        kept.notes = "Ask the bank"
        db.session.commit()

        _saved(auth_client, template, recurrence_unit="")

        assert template.recurrence_rule is None
        assert _held(kept) == (None, _FEB_13, _FEB_13)
        assert transfer_amount(kept) == Decimal("50.00")

        _move(auth_client, kept, seed_periods[4])

        assert _held(kept) == (None, None, _FEB_27)
        assert transfer_amount(kept) == Decimal("60.00")

    @pytest.mark.usefixtures("on_feb_14", "seed_periods")
    def test_a_repeat_put_back_plans_no_paid_transfer_again(
        self, auth_client, seed_user,
    ):
        """Feb 13's was paid; stopped and started again, Feb 13 still has the one."""
        template = self._every_payday(seed_user)
        paid = self._on(template, _FEB_13)
        response = auth_client.post(f"/transfers/instance/{paid.id}/mark-done")
        assert response.status_code == 200, response.data[:400]
        db.session.refresh(paid)
        assert paid.status_id == ref_cache.status_id(StatusEnum.DONE)
        _saved(auth_client, template, recurrence_unit="")
        assert _held(paid) == (None, _FEB_13, _FEB_13)

        _saved(
            auth_client, template,
            recurrence_unit=str(
                ref_cache.recurrence_unit_id(RecurrenceUnitEnum.PERIOD),
            ),
            interval_n="1", starts_on=_FEB_13.isoformat(),
        )

        assert _held(paid) == (_FEB_13, _FEB_13, _FEB_13)
        assert db.session.query(Transfer).filter_by(
            transfer_template_id=template.id, pay_period_id=paid.pay_period_id,
        ).count() == 1

    @pytest.mark.usefixtures("on_feb_14")
    def test_one_moved_since_is_taken_back_into_the_repeat(
        self, auth_client, seed_user, seed_periods,
    ):
        """Feb 13's is left for its note and moved to Feb 27, then every payday from Feb 27.

        The move left it answering no occurrence.  Feb 27 has the one transfer, first in
        the new repeat, at Feb 27's $60.00.
        """
        template = self._every_payday(seed_user)
        template_amount_service.set_amount(
            template, Decimal("60.00"), effective_on=_FEB_27,
        )
        kept = self._on(template, _FEB_13)
        kept.notes = "Ask the bank"
        db.session.commit()
        _saved(auth_client, template, recurrence_unit="")
        _move(auth_client, kept, seed_periods[4])
        assert _held(kept) == (None, None, _FEB_27)
        assert kept.place_in_line is None

        _saved(
            auth_client, template,
            recurrence_unit=str(
                ref_cache.recurrence_unit_id(RecurrenceUnitEnum.PERIOD),
            ),
            interval_n="1", starts_on=_FEB_27.isoformat(),
        )

        assert _held(kept) == (_FEB_27, _FEB_27, _FEB_27)
        assert [held for held in _line(template) if held[0] >= _FEB_13][:2] == [
            (_FEB_27, 1), (date(2026, 3, 13), 2),
        ]
        assert transfer_amount(kept) == Decimal("60.00")

    @pytest.mark.usefixtures("on_feb_14")
    def test_two_left_over_due_together_are_both_owed(
        self, auth_client, seed_user, seed_periods,
    ):
        """Jan 16's and Jan 30's were never sent; both are put on Feb 27, and it repeats again.

        Two payments may be due on one day (ruling#5996).  Feb 27 is the repeat's first
        date, and the one dated there by hand is its row; the other, given no day, is owed
        beside it, through a rename and a new price that reaches the repeat's rows alone.
        """
        template = self._every_payday(seed_user)
        _saved(auth_client, template, recurrence_unit="")
        by_hand, following = (
            db.session.query(Transfer).filter_by(
                transfer_template_id=template.id, occurs_on=day,
            ).one() for day in (_JAN_16, _JAN_30)
        )
        _move(auth_client, by_hand, seed_periods[4], due_date=_FEB_27.isoformat())
        _move(auth_client, following, seed_periods[4])
        assert _held(following) == (None, None, _FEB_27)

        _made_monthly(auth_client, template, _FEB_27)
        _saved(auth_client, template, name="Sweep again")
        _saved(auth_client, template, amount="70.00")

        assert _held(by_hand) == (_FEB_27, _FEB_27, _FEB_27)
        assert _held(following) == (_FEB_27, None, _FEB_27)
        assert (by_hand.place_in_line, following.place_in_line) == (1, None)
        assert not (by_hand.is_deleted or following.is_deleted)
        assert _reads(by_hand, _FEB_14) == Decimal("70.00")
        assert _reads(following, _FEB_14) == Decimal("50.00")

    @pytest.mark.usefixtures("on_feb_14")
    def test_what_each_transfer_keeps(self, auth_client, seed_user, seed_periods):
        """Only a payday the repeat gave goes, and only where the day shown is the same."""
        template = self._every_payday(seed_user)
        rows = db.session.query(Transfer).filter_by(
            transfer_template_id=template.id,
        ).order_by(Transfer.pay_period_id).limit(5).all()
        deleted, by_hand, another_day, no_occurrence, on_a_card = rows
        deleted.is_deleted = True
        by_hand.is_override = True
        another_day.stated_due_date = _FEB_5
        no_occurrence.place_in_line = no_occurrence.occurs_on = None
        on_a_card.on_card_from = date(2026, 3, 1)
        db.session.commit()

        transfer_service.undate_transfers_of_a_stopped_repeat(template)
        db.session.commit()

        assert [_held(row) for row in rows] == [
            (None, date(2026, 1, 2), date(2026, 1, 2)),
            (None, _JAN_16, _JAN_16),
            (_FEB_5, _JAN_30, _FEB_5),
            (_FEB_13, None, _FEB_13),
            (_FEB_27, _FEB_27, _FEB_27),
        ]
        assert [period.start_date for period in seed_periods[:5]] == [
            row.payday for row in rows
        ]


@pytest.mark.usefixtures("on_feb_14", "seed_periods")
def test_a_cards_payment_given_a_repeat_dates_what_it_finds(seed_user):
    """The card's page writes a repeat onto a payment that has none, the second such door."""
    card = _card(seed_user)
    template = _payoff(seed_user, card)
    row = db.session.query(Transfer).filter_by(
        transfer_template_id=template.id, occurs_on=_FEB_13,
    ).one()
    clear_the_schedule(template)
    row.stated_due_date = row.occurs_on = None
    db.session.commit()
    settings = db.session.query(CardPaymentSettings).filter_by(
        transfer_template_id=template.id,
    ).one()

    card_payoff.switch_payment(
        settings,
        card_payoff.PaymentShape(
            CardPaymentModeEnum.CARD_BALANCE, RecurrenceUnitEnum.PERIOD,
        ),
        BalanceContext.build(seed_user["user"].id),
    )
    db.session.commit()

    assert _held(row) == (_FEB_13, _FEB_13, _FEB_13)
