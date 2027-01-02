"""How close a finished paycheck came to what Shekel showed for it.

:mod:`app.services.forecast_comparison`, step#7101's task#7884.  A forecast is written down
January 17, things happen, and a finished paycheck is compared with it on March 1.  Each case
states by hand what was shown, what it came to and each reason for the difference; :func:`_close`
also checks that the parts add up, and that what it came to is the Budget screen's own figure.

**The schedule**, ``seed_periods``: ten biweekly paychecks from 2026-01-02, so paychecks end
January 15 and 29, February 12 and 26, March 12 and 26, April 9 and 23, May 7 and 21.  Checking
opens with $1,000.00.  Every figure is invented.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import CardItemKindEnum, ItemlessMoneyEnum, StatusEnum
from app.extensions import db
from app.models.account import Account
from app.services import transfer_service
from app.services.balance_at import BalanceContext, grid_balance_view
from app.services.definition_delete import permanently_delete_definition
from app.services.forecast_comparison import Why, how_close
from app.services.item_join import join_for
from app.services.item_of_a_name import ItemName
from app.services.purchase_row import SavedWith, put_in, row_asked_for
from app.services.transaction_service import delete_transaction
from tests._card_charges import groceries_envelope, post_charge, swipe_card, visa_at_29_owing_800
from tests._card_items import charged_under, redeemed_by_hand
from tests._card_payments import one_off_payment, settle_payment
from tests._card_terms import a_visa, visa_earning_cash_back, visa_opened_owing
from tests._empty import EMPTY_TUPLE
from tests._events import bought, paid, reopened
from tests._kept_forecasts import settings_of, write_down
from tests._recurring_items import monthly_bill, row_answering
from tests._statement_rows import an_import
from tests._test_helpers import add_txn, an_entered_day, generate_row_of

_KEPT = date(2026, 1, 17)
_JAN_20 = date(2026, 1, 20)
_JAN_21 = date(2026, 1, 21)
_JAN_29 = date(2026, 1, 29)
_FEB_10 = date(2026, 2, 10)
_FEB_12 = date(2026, 2, 12)
_FEB_13 = date(2026, 2, 13)
_FEB_15 = date(2026, 2, 15)
_FEB_26 = date(2026, 2, 26)
_MAR_1 = date(2026, 3, 1)


def _dollars(amount):
    """*amount* as money."""
    return Decimal(amount)


def _close(seed_user, ends_on=_FEB_12, as_of=_MAR_1, forecasts_back=None):
    """How close the paycheck ending *ends_on* came, read on *as_of*, once its parts add up."""
    db.session.commit()
    db.session.expire_all()
    ctx = BalanceContext.build(seed_user["user"].id, as_of=as_of)
    close = how_close(ctx, settings_of(seed_user), ends_on, forecasts_back)
    if close is None:
        return None
    [period] = [one for one in ctx.reported_periods() if one.end_date == ends_on]
    checking = db.session.get(Account, seed_user["account"].id)
    assert close.came_to == grid_balance_view(checking, ctx).columns[period.period_id].balance
    for item in close.items:
        assert sum(item.why.values()) == item.difference == item.came - item.planned, item
    assert close.difference == sum(
        (item.difference for item in close.items), _dollars("0.00"),
    ) + sum((card.more_owed for card in close.cards), _dollars("0.00"))
    return close


def _why(close):
    """``{item's name, or the kind of money: {reason: amount}}`` of *close*."""
    return {item.name or item.thing.money_kind: item.why for item in close.items}


def _shown_and_came(close):
    """What was shown and what it came to."""
    return close.compared.balance, close.came_to


def _streaming(seed_user):
    """$100.00 on the 10th of each month from February 10: its February row."""
    return row_answering(
        monthly_bill(seed_user, seed_user["account"], _FEB_10), _FEB_10,
    )


@pytest.mark.usefixtures("seed_periods")
class TestABillPlannedForFebruary10:
    """$100.00 planned by February 12, so $900.00 was shown for that day."""

    def test_paid_as_planned_is_no_difference(self, seed_user):
        """1,000.00 - 100.00 shown, and the same came."""
        row = _streaming(seed_user)
        write_down(seed_user, _KEPT)
        paid(row, on=_FEB_10)

        close = _close(seed_user)

        assert _shown_and_came(close) == (_dollars("900.00"), _dollars("900.00"))
        assert close.items == EMPTY_TUPLE

    def test_paid_for_more_after_the_paycheck_is_late_and_nothing_more(self, seed_user):
        """$104.00 on February 15: late $100.00 by the 12th, and $4.00 over by the 26th."""
        row = _streaming(seed_user)
        write_down(seed_user, _KEPT)
        paid(row, on=_FEB_15, amount=_dollars("104.00"))

        by_then, one_later = _close(seed_user), _close(seed_user, _FEB_26)

        assert _shown_and_came(by_then) == (_dollars("900.00"), _dollars("1000.00"))
        assert _why(by_then) == {"Streaming": {Why.LATE: _dollars("100.00")}}
        assert _shown_and_came(one_later) == (_dollars("900.00"), _dollars("896.00"))
        assert _why(one_later) == {"Streaming": {Why.AMOUNT_OFF: _dollars("-4.00")}}

    def test_paid_for_less_after_the_paycheck_is_late_only_for_what_came(self, seed_user):
        """$60.00 on February 15: $60.00 was late, and the other $40.00 was never owed."""
        row = _streaming(seed_user)
        write_down(seed_user, _KEPT)
        paid(row, on=_FEB_15, amount=_dollars("60.00"))

        assert _why(_close(seed_user)) == {
            "Streaming": {Why.LATE: _dollars("60.00"), Why.AMOUNT_OFF: _dollars("40.00")},
        }

    def test_what_was_planned_and_came_is_said_without_what_came_late(self, seed_user):
        """February's cost $104.00, and March's $100.00 was paid after March 12.

        $200.00 was planned by then and $104.00 came: $100.00 late, so of the $100.00 left
        $104.00 came.
        """
        february = _streaming(seed_user)
        write_down(seed_user, _KEPT)
        paid(february, on=_FEB_10, amount=_dollars("104.00"))

        [streaming] = _close(seed_user, date(2026, 3, 12), date(2026, 3, 20)).items

        assert (streaming.planned, streaming.came) == (_dollars("-200.00"), _dollars("-104.00"))
        assert streaming.why == {Why.LATE: _dollars("100.00"), Why.AMOUNT_OFF: _dollars("-4.00")}
        assert streaming.amount_off == (_dollars("-100.00"), _dollars("-104.00"))

    def test_what_was_planned_and_came_is_said_without_what_came_early(self, seed_user):
        """$101.50 on January 20, planned for February: of nothing planned by then, $1.50 came."""
        row = _streaming(seed_user)
        write_down(seed_user, _KEPT)
        paid(row, on=_JAN_20, amount=_dollars("101.50"))

        [streaming] = _close(seed_user, _JAN_29).items

        assert streaming.amount_off == (_dollars("0.00"), _dollars("-1.50"))

    def test_still_not_paid_is_late(self, seed_user):
        """On March 1 it is still to be paid, so it was not paid by February 12."""
        _streaming(seed_user)
        write_down(seed_user, _KEPT)

        assert _why(_close(seed_user)) == {"Streaming": {Why.LATE: _dollars("100.00")}}

    def test_paid_a_paycheck_before_is_early(self, seed_user):
        """$101.50 on January 20: by January 29, early $100.00 and $1.50 over."""
        row = _streaming(seed_user)
        write_down(seed_user, _KEPT)
        paid(row, on=_JAN_20, amount=_dollars("101.50"))

        close = _close(seed_user, _JAN_29)

        assert _shown_and_came(close) == (_dollars("1000.00"), _dollars("898.50"))
        assert _why(close) == {
            "Streaming": {Why.EARLY: _dollars("-100.00"), Why.AMOUNT_OFF: _dollars("-1.50")},
        }

    def test_paid_before_the_forecast_and_put_in_after_it_is_early(self, seed_user):
        """Paid on January 16, which was put in after the 17th: early, and not money put in later.

        By February 12, when it was due, it is no difference at all.
        """
        row = _streaming(seed_user)
        write_down(seed_user, _KEPT)
        paid(row, on=date(2026, 1, 16))

        assert _why(_close(seed_user, _JAN_29)) == {"Streaming": {Why.EARLY: _dollars("-100.00")}}
        assert _close(seed_user).items == EMPTY_TUPLE

    def test_taken_off_the_plan_is_no_longer_planned(self, seed_user):
        """February's was deleted: $100.00 is still in checking."""
        row = _streaming(seed_user)
        write_down(seed_user, _KEPT)
        delete_transaction(row, row.user_id)

        assert _why(_close(seed_user)) == {
            "Streaming": {Why.NO_LONGER_PLANNED: _dollars("100.00")},
        }

    def test_an_item_deleted_since_keeps_the_name_it_had(self, seed_user):
        """The whole bill was deleted, so its name is the forecast's."""
        row = _streaming(seed_user)
        write_down(seed_user, _KEPT)
        permanently_delete_definition(row.template)

        assert _why(_close(seed_user)) == {
            "Streaming": {Why.NO_LONGER_PLANNED: _dollars("100.00")},
        }

    def test_an_item_renamed_since_has_its_present_name(self, seed_user):
        """Streaming is Films now."""
        row = _streaming(seed_user)
        write_down(seed_user, _KEPT)
        row.template.name = "Films"

        assert _why(_close(seed_user)) == {"Films": {Why.LATE: _dollars("100.00")}}


class TestMoneyTheForecastDidNotPlan:
    """What was not in the plan, and what was put in later for a day already counted."""

    def test_added_since_and_put_in_later(self, seed_user, seed_periods):
        """Shoes, $35.00 on January 20; and Stamps, $12.00 on January 16, put in after the 17th."""
        write_down(seed_user, _KEPT)
        for name, amount, on in (
            ("Shoes", "35.00", _JAN_20), ("Stamps", "12.00", date(2026, 1, 16)),
        ):
            add_txn(
                db.session, seed_user, seed_periods[1], name, amount,
                status_enum=StatusEnum.DONE, due_date=on, settled_on=on,
            )

        close = _close(seed_user)

        assert _shown_and_came(close) == (_dollars("1000.00"), _dollars("953.00"))
        assert _why(close) == {
            "Shoes": {Why.ADDED_SINCE: _dollars("-35.00")},
            "Stamps": {Why.PUT_IN_LATER: _dollars("-12.00")},
        }

    def test_a_bill_marked_paid_later_for_an_earlier_day_is_not_off(self, seed_user, seed_periods):
        """Water, $90.00 due January 12 and unpaid on the 17th, was paid on the 16th.

        The forecast had it still to come and the records now have it gone: one payment, and no
        difference on any day.
        """
        water = add_txn(
            db.session, seed_user, seed_periods[0], "Water", "90.00", due_date=date(2026, 1, 12),
        )
        write_down(seed_user, _KEPT)
        paid(water, on=date(2026, 1, 16))

        close = _close(seed_user, _JAN_29)

        assert _shown_and_came(close) == (_dollars("910.00"), _dollars("910.00"))
        assert close.items == EMPTY_TUPLE

    def test_a_payment_moved_to_a_later_day_is_not_off(self, seed_user, seed_periods):
        """Water was put down as paid January 12, and the bank took it on the 20th."""
        water = add_txn(
            db.session, seed_user, seed_periods[0], "Water", "90.00", due_date=date(2026, 1, 12),
            status_enum=StatusEnum.DONE, settled_on=date(2026, 1, 12),
        )
        write_down(seed_user, _KEPT)
        reopened(water)
        paid(water, on=_JAN_20)

        assert _close(seed_user, _JAN_29).items == EMPTY_TUPLE

    def test_what_went_and_what_came_for_one_item_are_one_amount_off(
        self, seed_user, seed_periods,
    ):
        """Groceries' $300.00 of January 16 was deleted, and $320.00 spent in the next paycheck.

        $20.00 more than planned, not $300.00 gone and $320.00 added.
        """
        groceries = groceries_envelope(seed_user, seed_periods[1], "300.00")
        write_down(seed_user, _KEPT)
        template = groceries.template
        delete_transaction(groceries, groceries.user_id)
        later = generate_row_of(template, seed_periods[2])
        bought(later, _dollars("320.00"), _FEB_10, bank_day=_FEB_10)
        paid(later)

        assert _why(_close(seed_user)) == {"Groceries": {Why.AMOUNT_OFF: _dollars("-20.00")}}


class TestTwoRowsJoinedSince:
    """A joined row is one thing, whichever of its items the forecast named (step#6532).

    Books, $20.00, and Kobo, $12.99, are each bought once and planned for February 10, so $967.01
    was shown for February 12.  Kobo then takes Books' name.
    """

    @pytest.fixture(name="planned")
    def _planned(self, seed_user, seed_periods):
        """Plans one purchase of a name for February 10, or puts it down as paid January 12."""
        def planned(name, amount, is_paid=False):
            on = date(2026, 1, 12) if is_paid else _FEB_10
            return add_txn(
                db.session, seed_user, seed_periods[0 if is_paid else 2], name, amount,
                due_date=on, settled_on=on if is_paid else None,
                status_enum=StatusEnum.DONE if is_paid else StatusEnum.PROJECTED,
            )
        return planned

    @staticmethod
    def _join(goes, stays):
        """Rename the whole row of *goes* to *stays*'s name."""
        join_for(goes.template, ItemName.of(stays.template), this_payday=_JAN_29).make()
        db.session.commit()

    @staticmethod
    def _rename(goes, stays):
        """Rename *goes* alone, the only purchase in its row, to *stays*'s name."""
        row = row_asked_for(goes, {"name": stays.name})
        assert row.joins_another
        put_in(goes, row, SavedWith(
            day=goes.due_date, is_envelope=False,
            leftover_answer_id=goes.template.leftover_answer_id, companion_visible=False,
        ))
        db.session.commit()

    @pytest.mark.parametrize("way", ("_join", "_rename"))
    def test_both_paid_as_planned_is_no_difference(self, seed_user, planned, way):
        """Kobo's $12.99 was planned, and came, though its row is gone."""
        books, kobo = planned("Books", "20.00"), planned("Kobo", "12.99")
        write_down(seed_user, _KEPT)
        getattr(self, way)(kobo, books)
        paid(books, on=_FEB_10)
        paid(kobo, on=_FEB_10)

        close = _close(seed_user)

        assert _shown_and_came(close) == (_dollars("967.01"), _dollars("967.01"))
        assert close.items == EMPTY_TUPLE

    def test_what_was_late_of_either_is_the_joined_rows(self, seed_user, planned):
        """Books was paid and Kobo's $12.99 was not, so $12.99 of Books' $32.99 is late."""
        books, kobo = planned("Books", "20.00"), planned("Kobo", "12.99")
        write_down(seed_user, _KEPT)
        self._join(kobo, books)
        paid(books, on=_FEB_10)

        [item] = _close(seed_user).items

        assert (item.name, item.planned, item.came) == (
            "Books", _dollars("-32.99"), _dollars("-20.00"),
        )
        assert item.why == {Why.LATE: _dollars("12.99")}

    def test_what_had_moved_before_is_no_difference(self, seed_user, planned):
        """Both were paid January 12: nothing came or went of either since."""
        books, kobo = planned("Books", "20.00", True), planned("Kobo", "12.99", True)
        write_down(seed_user, _KEPT)
        self._join(kobo, books)

        close = _close(seed_user)

        assert _shown_and_came(close) == (_dollars("967.01"), _dollars("967.01"))
        assert close.items == EMPTY_TUPLE

    def test_a_row_joined_twice_is_the_last(self, seed_user, planned):
        """Kobo went in Books, and Books in Reading, $5.00: all $37.99 of it is late."""
        kobo, books, reading = (
            planned("Kobo", "12.99"), planned("Books", "20.00"), planned("Reading", "5.00"),
        )
        write_down(seed_user, _KEPT)
        self._join(kobo, books)
        self._join(books, reading)

        assert _why(_close(seed_user)) == {"Reading": {Why.LATE: _dollars("37.99")}}

    def test_a_joined_row_deleted_since_keeps_the_names_it_had(self, seed_user, planned):
        """Each is no longer planned, by what the forecast called it."""
        books, kobo = planned("Books", "20.00"), planned("Kobo", "12.99")
        write_down(seed_user, _KEPT)
        self._join(kobo, books)
        permanently_delete_definition(books.template)

        assert _why(_close(seed_user)) == {
            "Books": {Why.NO_LONGER_PLANNED: _dollars("20.00")},
            "Kobo": {Why.NO_LONGER_PLANNED: _dollars("12.99")},
        }


class TestCheckingAndItsCard:
    """An item is one item whichever it was paid from, and what is left is owed on the card."""

    def test_groceries_planned_from_checking_and_partly_put_on_the_card(
        self, seed_user, seed_periods,
    ):
        """$300.00 planned; $240.00 from checking, $75.00 on the card, $65.00 paid to it.

        Groceries came to $315.00, $15.00 over, and the card is owed 75 - 65 = $10.00 more.  So
        checking came to 1,000 - 240 - 65 = $695.00, $5.00 under the $700.00 shown.  The $10.00
        is spent though checking has not paid it, so he is judged $15.00 under (ruling#7898).
        """
        card = a_visa(seed_user)
        groceries = groceries_envelope(seed_user, seed_periods[1], "300.00")
        write_down(seed_user, _KEPT)
        bought(groceries, _dollars("240.00"), _JAN_20, bank_day=_JAN_20)
        swipe_card(seed_user, groceries, card, "75.00", _JAN_21)
        paid(groceries)
        settle_payment(
            one_off_payment(seed_user, card, seed_periods[1], "65.00", date(2026, 1, 25)),
            date(2026, 1, 25),
        )

        close = _close(seed_user)

        assert _shown_and_came(close) == (_dollars("700.00"), _dollars("695.00"))
        assert _why(close) == {"Groceries": {Why.AMOUNT_OFF: _dollars("-15.00")}}
        [owed] = close.cards
        assert (owed.card.id, owed.shown, owed.came_to, owed.more_owed) == (
            card.id, _dollars("0.00"), _dollars("-10.00"), _dollars("10.00"),
        )
        judged = close.judged_by(settings_of(seed_user))
        assert (judged.timing, judged.apart_from_timing) == (_dollars("10.00"), _dollars("-15.00"))

    def test_a_card_archived_since_is_still_compared(self, seed_user, seed_periods):
        """$80.00 of groceries went on a card archived since: they are not $80.00 under."""
        card = a_visa(seed_user)
        groceries = groceries_envelope(seed_user, seed_periods[1], "80.00")
        write_down(seed_user, _KEPT)
        swipe_card(seed_user, groceries, card, "80.00", _JAN_21)
        paid(groceries)
        card.is_active = False

        close = _close(seed_user)

        assert close.items == EMPTY_TUPLE
        assert [owed.more_owed for owed in close.cards] == [_dollars("80.00")]

    @pytest.mark.parametrize("opened_on", [None, _JAN_20])
    def test_a_card_added_since_is_compared_from_that_day(
        self, seed_user, seed_periods, opened_on,
    ):
        """$80.00 of groceries on a card the forecast had not heard of.

        It was owed $800.00 for a purchase of January 3, in its records from the start; or $500.00
        as its records begin, on January 20.  Neither is a miss of the forecast.  Read by January
        29, before the second one's first statement charges any interest.
        """
        groceries = groceries_envelope(seed_user, seed_periods[1], "80.00")
        write_down(seed_user, _KEPT)
        if opened_on is None:
            card, owed_then = a_visa(seed_user), "-800.00"
            post_charge(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
        else:
            card, owed_then = visa_opened_owing(seed_user, "500.00", opened_on), "-500.00"
        swipe_card(seed_user, groceries, card, "80.00", _JAN_21)
        paid(groceries)

        close = _close(seed_user, _JAN_29)

        assert close.items == EMPTY_TUPLE
        assert [(owed.shown, owed.more_owed) for owed in close.cards] == [
            (_dollars(owed_then), _dollars("80.00")),
        ]

    @pytest.mark.usefixtures("seed_periods")
    def test_a_card_opened_after_the_paycheck_ended_is_no_part_of_it(self, seed_user):
        """Its records begin February 20, eight days after the paycheck ended."""
        write_down(seed_user, _KEPT)
        visa_opened_owing(seed_user, "500.00", date(2026, 2, 20))

        close = _close(seed_user)

        assert (close.items, close.cards) == (EMPTY_TUPLE, EMPTY_TUPLE)

    def test_interest_worked_out_and_interest_charged_are_one_thing(self, seed_user, seed_periods):
        """$19.94 was worked out for the February 5 close, and the bank charged $20.15.

        $0.21 more, and not $19.94 that never came beside a $20.15 charge nobody planned.
        """
        card = visa_at_29_owing_800(seed_user, seed_periods)
        write_down(seed_user, date(2026, 1, 31))
        charged_under(
            seed_user, seed_periods, card, CardItemKindEnum.INTEREST,
            ("20.15", date(2026, 2, 5), date(2026, 2, 5)),
        )

        close = _close(seed_user)

        assert _why(close) == {
            ItemlessMoneyEnum.CARD_INTEREST: {Why.AMOUNT_OFF: _dollars("-0.21")},
        }
        assert [owed.more_owed for owed in close.cards] == [_dollars("0.21")]

    def test_less_interest_than_worked_out_is_not_late(self, seed_user, seed_periods):
        """$19.94 was worked out for the February 5 close, and the bank charged $12.00.

        $900.00 was bought on February 6, so the closes after it charge more than was worked out
        for them, and what is missing from this one is still not on its way.
        """
        card = visa_at_29_owing_800(seed_user, seed_periods)
        write_down(seed_user, date(2026, 1, 31))
        charged_under(
            seed_user, seed_periods, card, CardItemKindEnum.INTEREST,
            ("12.00", date(2026, 2, 5), date(2026, 2, 5)),
        )
        post_charge(seed_user, card, seed_periods[2], "900.00", date(2026, 2, 6))

        assert _why(_close(seed_user)) == {
            "Groceries": {Why.ADDED_SINCE: _dollars("-900.00")},
            ItemlessMoneyEnum.CARD_INTEREST: {Why.AMOUNT_OFF: _dollars("7.94")},
        }

    @pytest.mark.usefixtures("seed_periods")
    def test_cash_back_worked_out_and_cash_back_redeemed_are_one_thing(self, seed_user):
        """The card holds $25.00 as February begins, when it starts to redeem that by itself.

        It was planned for February 2, and is in its list for that day.
        """
        card = visa_earning_cash_back(seed_user, opening="25.00")
        write_down(seed_user, _KEPT)
        redeemed_by_hand(seed_user, card, "25.00", on=date(2026, 2, 2))

        close = _close(seed_user)

        assert close.items == EMPTY_TUPLE
        assert [(owed.shown, owed.more_owed) for owed in close.cards] == [
            (_dollars("25.00"), _dollars("0.00")),
        ]

    @pytest.mark.usefixtures("seed_periods", "seed_second_periods")
    def test_another_owners_card_is_no_part_of_it(self, seed_user, seed_second_user):
        """Their forecasts were written down the same day, their card's among them."""
        theirs = a_visa(seed_second_user)
        assert theirs.id in [kept.account_id for kept in write_down(seed_second_user, _KEPT)]
        write_down(seed_user, _KEPT)

        close = _close(seed_user)

        assert (close.items, close.cards) == (EMPTY_TUPLE, EMPTY_TUPLE)


def _paid_by_its_banks(payment, left_on, reached_on):
    """Pay a transfer: out of the one account on *left_on*, and into the other on *reached_on*."""
    transfer_service.settle_transfer(payment.id, payment.user_id, side_days=(
        transfer_service.SideDay(payment.from_account_id, an_entered_day(left_on)),
        transfer_service.SideDay(payment.to_account_id, an_entered_day(reached_on)),
    ))


class TestAPaymentToItsCard:
    """$400.00 from checking to a card owed $400.00 is one payment, though each bank dates its own.

    The paycheck ends February 12, and checking opened with $1,000.00.  Whether checking has paid
    the card yet is never a miss, so nothing here counts, whatever day either bank gives it.
    """

    @staticmethod
    def _owing_400(seed_user, seed_periods):
        """A card owed $400.00 since January 3."""
        card = a_visa(seed_user)
        post_charge(seed_user, card, seed_periods[0], "400.00", date(2026, 1, 3))
        return card

    @staticmethod
    def _off_and_more_owed(seed_user):
        """How far off checking came and how much more the card is owed, and nothing beside it."""
        close = _close(seed_user)
        assert close.items == EMPTY_TUPLE
        judged = close.judged_by(settings_of(seed_user))
        assert (judged.apart_from_timing, judged.is_close) == (_dollars("0.00"), True)
        [owed] = close.cards
        return close.difference, owed.more_owed

    @pytest.mark.parametrize("is_planned", [True, False])
    @pytest.mark.parametrize(("banks", "off"), [
        ((_FEB_12, _FEB_12), "-400.00"),
        ((_FEB_12, _FEB_13), "-400.00"),
        ((_FEB_13, _FEB_12), "0.00"),
        ((_FEB_13, _FEB_13), "0.00"),
    ])
    def test_not_planned_by_the_last_day_it_is_paid_early_once_checking_has(
        self, seed_user, seed_periods, is_planned, banks, off,
    ):
        """Planned for February 15, or by nobody: $1,000.00 was shown, and $400.00 owed.

        Out of checking by the 12th, it came to $600.00 with $400.00 less owed.  Out on the 13th,
        it is as it was shown, though the card has the money a day before.
        """
        card = self._owing_400(seed_user, seed_periods)
        if not is_planned:
            write_down(seed_user, _KEPT)
        payment = one_off_payment(seed_user, card, seed_periods[3], "400.00", _FEB_15)
        if is_planned:
            write_down(seed_user, _KEPT)
        _paid_by_its_banks(payment, *banks)

        assert self._off_and_more_owed(seed_user) == (_dollars(off), _dollars(off))

    @pytest.mark.parametrize(("banks", "off"), [
        ((_FEB_12, _FEB_13), "0.00"),
        ((_FEB_13, _FEB_12), "400.00"),
    ])
    def test_planned_by_the_last_day_it_is_paid_late_until_checking_has(
        self, seed_user, seed_periods, banks, off,
    ):
        """Planned for February 10: $600.00 was shown, and nothing owed.

        Out of checking by the 12th, it is as it was shown.  Out on the 13th, it came to
        $1,000.00 with $400.00 more owed.
        """
        card = self._owing_400(seed_user, seed_periods)
        payment = one_off_payment(seed_user, card, seed_periods[2], "400.00", _FEB_10)
        write_down(seed_user, _KEPT)
        _paid_by_its_banks(payment, *banks)

        assert self._off_and_more_owed(seed_user) == (_dollars(off), _dollars(off))

    def test_a_plan_that_has_two_days_is_one_payment_too(self, seed_user, seed_periods):
        """Due February 15 and put in the paycheck before: out of checking by the 12th.

        Checking holds it back by the end of its paycheck, and the card counts it from its day.
        Paid the 12th on both, it came to the $600.00 that was shown.
        """
        card = self._owing_400(seed_user, seed_periods)
        payment = one_off_payment(seed_user, card, seed_periods[2], "400.00", _FEB_15)
        write_down(seed_user, _KEPT)
        _paid_by_its_banks(payment, _FEB_12, _FEB_12)

        assert self._off_and_more_owed(seed_user) == (_dollars("0.00"), _dollars("0.00"))


@pytest.mark.usefixtures("seed_periods")
class TestWhetherItWasClose:
    """The owner's two settings, $250.00 and 7 days as they start, on what is apart from timing."""

    def _judged(self, seed_user, ends_on=_FEB_12):
        """How the paycheck ending *ends_on* is judged by the settings as they stand."""
        return _close(seed_user, ends_on).judged_by(settings_of(seed_user))

    @pytest.mark.parametrize(("paid_on", "days", "timing"), [
        # Planned February 10.  The 17th is 7 days late, and the 18th 8.
        (date(2026, 2, 17), 7, "100.00"),
        (date(2026, 2, 18), 7, "0.00"),
        (date(2026, 2, 18), 8, "100.00"),
        (_FEB_15, 0, "0.00"),
    ])
    def test_late_by_the_days_allowed_is_timing_and_by_one_more_is_not(
        self, seed_user, paid_on, days, timing,
    ):
        """$100.00 of a bill is still in checking on February 12: timing, or all of it counts."""
        row = _streaming(seed_user)
        write_down(seed_user, _KEPT)
        paid(row, on=paid_on)
        settings_of(seed_user).early_late_days = days

        judged = self._judged(seed_user)

        assert judged.timing == _dollars(timing)
        assert judged.apart_from_timing == _dollars("100.00") - _dollars(timing)

    @pytest.mark.parametrize(("paid_on", "timing"), [
        # Paid by January 29 and planned February 10: 12 days early, and 25 where it was put in
        # after the forecast for a day before it.
        (_JAN_29, {12: "-100.00"}),
        (date(2026, 1, 16), {25: "-100.00"}),
    ])
    def test_early_is_counted_from_the_day_it_was_planned_for(self, seed_user, paid_on, timing):
        """$100.00 that left checking a paycheck before it was due."""
        row = _streaming(seed_user)
        write_down(seed_user, _KEPT)
        paid(row, on=paid_on)

        [streaming] = _close(seed_user, _JAN_29).items

        assert streaming.days_off == {day: _dollars(amount) for day, amount in timing.items()}

    def test_an_envelopes_money_is_late_only_once_its_paycheck_is_over(
        self, seed_user, seed_periods,
    ):
        """$100.00 of groceries, planned January 30 for the paycheck through February 12.

        $60.00 left checking on February 15, 3 days after that, and $70.00 on the 25th, 13 days
        after.  Each payment has its own days, and only the $100.00 planned was late: $60.00 by 3
        days, which does not count, and $40.00 by 13, which does.
        """
        groceries = groceries_envelope(seed_user, seed_periods[2], "100.00")
        write_down(seed_user, _KEPT)
        for amount, on in (("60.00", _FEB_15), ("70.00", date(2026, 2, 25))):
            bought(groceries, _dollars(amount), on, bank_day=on)
        paid(groceries)

        [late] = _close(seed_user).items

        assert late.days_off == {3: _dollars("60.00"), 13: _dollars("40.00")}
        assert self._judged(seed_user).apart_from_timing == _dollars("40.00")

    @pytest.mark.parametrize(("off", "is_close"), [
        ("250.00", True), ("250.01", False), ("-250.00", True), ("-250.01", False),
    ])
    def test_close_is_up_to_the_amount_either_way(self, seed_user, seed_periods, off, is_close):
        """Money nobody planned, in or out: $250.00 is within $250.00 and a cent more is not."""
        write_down(seed_user, _KEPT)
        add_txn(
            db.session, seed_user, seed_periods[1], "Surprise", off.lstrip("-"),
            status_enum=StatusEnum.DONE if off.startswith("-") else StatusEnum.RECEIVED,
            due_date=_JAN_20, settled_on=_JAN_20, is_income=not off.startswith("-"),
        )

        judged = self._judged(seed_user)

        assert (judged.apart_from_timing, judged.is_close) == (_dollars(off), is_close)

    def test_the_owner_changes_what_is_close(self, seed_user, seed_periods):
        """$35.00 nobody planned is close at $250.00, and is not once he says $20.00."""
        write_down(seed_user, _KEPT)
        add_txn(
            db.session, seed_user, seed_periods[1], "Shoes", "35.00",
            status_enum=StatusEnum.DONE, due_date=_JAN_20, settled_on=_JAN_20,
        )
        assert self._judged(seed_user).is_close

        settings_of(seed_user).close_within_amount = _dollars("20.00")

        assert not self._judged(seed_user).is_close


@pytest.mark.usefixtures("seed_periods")
class TestWhichForecast:
    """The last kept three months before the paycheck ends or longer, unless he picks another.

    Counted back from the newest, 0; the oldest where none is as old as was asked.
    """

    @pytest.mark.parametrize("ends_on, kept_on", [
        # Three months before are January 23, and February 7 to the day.
        (date(2026, 4, 23), _KEPT),
        (date(2026, 5, 7), date(2026, 2, 7)),
        # None is as old as December 26 or October 29, so the oldest there is.
        (date(2026, 3, 26), _KEPT),
        (_JAN_29, _KEPT),
    ])
    def test_the_one_compared_with(self, seed_user, ends_on, kept_on):
        """Kept January 17, and February 7 and 14, and read on May 21."""
        for day in (_KEPT, date(2026, 2, 7), date(2026, 2, 14)):
            [_kept] = write_down(seed_user, day)

        close = _close(seed_user, ends_on, as_of=date(2026, 5, 21))

        assert close.compared.kept_on == kept_on

    @pytest.mark.parametrize(("forecasts_back", "shown", "why"), [
        (0, "650.00", {"Paint": {Why.AMOUNT_OFF: Decimal("10.00")}}),
        (1, "700.00", {"Paint": {Why.ADDED_SINCE: Decimal("-40.00")}}),
        (2, "1000.00", {
            "Repairs": {Why.ADDED_SINCE: Decimal("-300.00")},
            "Paint": {Why.ADDED_SINCE: Decimal("-40.00")},
        }),
        # It was never shown four forecasts back, so by the oldest there is.
        (4, "1000.00", {
            "Repairs": {Why.ADDED_SINCE: Decimal("-300.00")},
            "Paint": {Why.ADDED_SINCE: Decimal("-40.00")},
        }),
    ])
    def test_the_plan_came_nearer_with_each_forecast(
        self, seed_user, seed_periods, forecasts_back, shown, why,
    ):
        """The paycheck of February 27 to March 12, in three forecasts, each nearer than the last.

        $1,000.00 on January 17; $700.00 on February 7, once $300.00 of repairs was planned; and
        $650.00 on February 14, once $50.00 of paint was.  The paint cost $40.00: it came to
        1,000 - 300 - 40 = $660.00.
        """
        paycheck = seed_periods[4]
        write_down(seed_user, _KEPT)
        repairs = add_txn(db.session, seed_user, paycheck, "Repairs", "300.00", due_date=_MAR_1)
        write_down(seed_user, date(2026, 2, 7))
        paint = add_txn(db.session, seed_user, paycheck, "Paint", "50.00", due_date=_MAR_1)
        write_down(seed_user, date(2026, 2, 14))
        paid(repairs, on=_MAR_1)
        paid(paint, on=_MAR_1, amount=_dollars("40.00"))

        close = _close(seed_user, date(2026, 3, 12), date(2026, 3, 13), forecasts_back)

        assert close.forecasts == (
            (_KEPT, _dollars("1000.00")),
            (date(2026, 2, 7), _dollars("700.00")),
            (date(2026, 2, 14), _dollars("650.00")),
        )
        assert _shown_and_came(close) == (_dollars(shown), _dollars("660.00"))
        assert _why(close) == why

    def test_none_speaks_for_a_paycheck_that_had_ended(self, seed_user):
        """The paycheck of January 15 was over before the first was kept."""
        write_down(seed_user, _KEPT)

        assert _close(seed_user, date(2026, 1, 15)) is None

    def test_a_paycheck_not_over_is_refused(self, seed_user):
        """On its own last day more of it can still happen."""
        write_down(seed_user, _KEPT)

        with pytest.raises(ValueError, match="2026-02-12 has not ended by 2026-02-12"):
            _close(seed_user, as_of=_FEB_12)


@pytest.mark.usefixtures("seed_periods")
class TestSoFar:
    """It may still change until the bank's files reach the paycheck's last day."""

    def test_until_the_files_for_checking_reach_its_last_day(self, seed_user):
        """Files through February 11 leave the 12th unseen, and one through the 12th ends it."""
        write_down(seed_user, _KEPT)
        an_import(seed_user, declared=(date(2026, 1, 1), date(2026, 2, 11)))
        assert _close(seed_user).files_reach == date(2026, 2, 11)

        an_import(seed_user, declared=(date(2026, 2, 5), _FEB_12))
        assert _close(seed_user).files_reach is None

    def test_until_the_cards_files_do_too(self, seed_user):
        """Checking's reach the 12th and the card's the 5th."""
        card = a_visa(seed_user)
        write_down(seed_user, _KEPT)
        an_import(seed_user, declared=(date(2026, 1, 1), _FEB_12))
        an_import(seed_user, card, declared=(date(2026, 1, 1), date(2026, 2, 5)))

        assert _close(seed_user).files_reach == date(2026, 2, 5)

    def test_an_account_no_file_is_imported_for_is_not_waited_for(self, seed_user):
        """Neither checking nor the card has a file."""
        a_visa(seed_user)
        write_down(seed_user, _KEPT)

        assert _close(seed_user).files_reach is None
