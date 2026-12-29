"""
Shekel Budget App -- which row is left over is read off the row, never off the edited repeat

Plan step **credit_card:CC-6**, its task#5092 (**ruling#4960** and
**ruling#5109**).  An edit keeps an unpaid row left over from a paycheck that has ended and
replaces one whose paycheck is still open.  Which of the two a row is, is where its repeat
FIRST funded it, the day saved on the row (``first_due_on``).

**The failing control.**  The save asked the repeat it was about to leave, which had never
placed the row.  So one save paid a bill twice, or deleted one still owed: each figure below
was measured at $800.00 or $1,000.00 where one bill leaves $900.00.

**A second save is asked in most cases**, because two other readings of the row were
measured right after the first and wrong after it: the repeat before the save is by then the
new one, and a due date is moved by a card.

**The money unless a case says otherwise.**  Paydays are Jan 2, Jan 16, Jan 30, Feb 13 and
Feb 27; today is Feb 14, Jan 30's paycheck over; checking opens at $1,000.00 and is read at
the end of Feb 13's paycheck.  One payment costs $100.00, stated from Jan 1, and an edit that
prices it again does so from today.  Every save posts what its page renders.
"""

import html
from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import PeriodPlacementEnum, RecurrenceUnitEnum
from app.extensions import db
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services.balance_at import BalanceContext, balance_at
from tests._card_terms import a_visa
from tests._definition_edits import post_edit, save_edit
from tests._held_clock import held_at
from tests._recurring_items import (
    empty_savings,
    fund_from,
    monthly_bill,
    monthly_transfer,
    price_read_at,
    row_answering,
)
from tests._test_helpers import state_template_price
from tests.test_routes.test_an_answer_takes_the_whole_edit import _answered, _follow, _type_over
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _checking, _live_dates, _placement
from tests.test_routes.test_card_repeating_row_moved import _move, _save
from tests.test_routes.test_definition_edit_strands_no_row import _account_opened_on

_JAN_30 = date(2026, 1, 30)
_FEB_1 = date(2026, 2, 1)
_FEB_5 = date(2026, 2, 5)
_FEB_10 = date(2026, 2, 10)
_FEB_13 = date(2026, 2, 13)
_FEB_14 = date(2026, 2, 14)
_FEB_20 = date(2026, 2, 20)
_FEB_26 = date(2026, 2, 26)
_FEB_27 = date(2026, 2, 27)
_MAR_20 = date(2026, 3, 20)
_APR_20 = date(2026, 4, 20)
_MAY_20 = date(2026, 5, 20)

_ONE_PAID = Decimal("900.00")

_ON_OR_AFTER = PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER
_CONTAINING = PeriodPlacementEnum.CONTAINING_DATE


@pytest.fixture(name="on_feb_14", autouse=True)
def _on_feb_14():
    """Today is Feb 14, inside Feb 13's paycheck and after Jan 30's."""
    with held_at(_FEB_14):
        yield


def _paying(seed_user, kind, starts_on=_FEB_5):
    """A monthly $100.00 *kind* out of checking from *starts_on*."""
    if kind == "transfer":
        template = monthly_transfer(seed_user, empty_savings(seed_user), starts_on, price="100.00")
    else:
        template = monthly_bill(seed_user, seed_user["account"], starts_on)
    db.session.commit()
    return template


def _raised_until_today(template, raised_from):
    """Raise *template* from its $100.00 to $120.00 on *raised_from*, and back from today.

    The way back is what leaves the price edit :func:`_left_over` makes, $120.00
    from today, a change to ask about.
    """
    state_template_price(template, Decimal("120.00"), effective_on=raised_from)
    state_template_price(template, Decimal("100.00"), effective_on=_FEB_14)
    db.session.commit()


def _left_over(client, seed_periods, template, occurs_on=_FEB_5):
    """Put *occurs_on*'s unpaid row in Feb 13's paycheck, typed over, and follow the template.

    Its own paycheck, Jan 30's, is over, and no hold keeps it: the next save's pass alone
    decides whether it stays.  The $130.00 typed is what a price edit asks about
    (step#5216, task#6440); the edit states $120.00 from today, so the row, handed back and
    due before that, reads $100.00 again.
    """
    row = _move(client, row_answering(template, occurs_on), seed_periods[3])
    _type_over(client, row, "130.00")
    _answered(client, template, _follow(row), amount="120.00")
    row = row_answering(template, occurs_on)
    assert row.pay_period_id == seed_periods[3].id
    return row.id


def _every_paycheck_from_today():
    """The recurrence controls of a repeat on every paycheck, the first due today.

    The date is stated: left alone, the new schedule starts after February, the month Feb
    5's bill is for (**ruling#5684**, ``test_a_change_of_rhythm``), and these cases are
    about a row whose own paycheck the new schedule falls in.
    """
    return {
        "starts_on": _FEB_14.isoformat(),
        "recurrence_unit": str(ref_cache.recurrence_unit_id(RecurrenceUnitEnum.PERIOD)),
        "interval_n": "1",
        "recurrence_placement": _placement(_CONTAINING),
    }


def _on_the_20th(placement, next_due=_FEB_20):
    """The recurrence controls that move a monthly repeat to the 20th from *next_due*.

    Feb 20 is February's unpaid bill, moved (**ruling#5860**).  Mar 20 is March's, and
    leaves February's where it is.
    """
    return {
        "starts_on": next_due.isoformat(), "recurrence_placement": _placement(placement),
    }


def _on_the_card(seed_user, card):
    """What *card* holds at the end of Feb 13's paycheck, negative when owed."""
    ctx = BalanceContext.build(seed_user["user"].id, as_of=_FEB_14)
    return balance_at(card, ctx, _FEB_26)


@pytest.mark.usefixtures("seed_periods")
@pytest.mark.parametrize("kind", ["bill", "transfer"])
class TestARowOfAnOpenPaycheckIsReplaced:
    """Due the 5th and funded on or after it, February's row is Feb 13's paycheck's own."""

    def test_the_repeat_moved_to_every_paycheck(self, auth_client, seed_user, kind):
        """Case (a): Feb 14's, typed today, replaces Feb 5's in Feb 13's paycheck.

        Both were left, and checking read $800.00.
        """
        paying = _paying(seed_user, kind)
        fund_from(paying, _ON_OR_AFTER)

        save_edit(auth_client, paying, **_every_paycheck_from_today())

        assert _live_dates(paying)[:3] == [_FEB_14, _FEB_27, date(2026, 3, 13)]
        assert _checking(seed_user, _FEB_26) == _ONE_PAID

        save_edit(auth_client, paying, name="Renamed")

        assert _live_dates(paying)[:3] == [_FEB_14, _FEB_27, date(2026, 3, 13)]
        assert _checking(seed_user, _FEB_26) == _ONE_PAID

    def test_the_repeat_moved_within_that_paycheck(self, auth_client, seed_user, kind):
        """Case (b): moved to the 20th, funded by the paycheck covering it, which is the same.

        The edited repeat funds Feb 5 from Jan 30's paycheck, so it called the row left over.
        """
        paying = _paying(seed_user, kind)
        fund_from(paying, _ON_OR_AFTER)

        save_edit(auth_client, paying, **_on_the_20th(_CONTAINING))

        assert _live_dates(paying) == [_FEB_20, _MAR_20, _APR_20, _MAY_20]
        assert _checking(seed_user, _FEB_26) == _ONE_PAID


@pytest.mark.parametrize("kind", ["bill", "transfer"])
class TestARowOfAnEndedPaycheckStays:
    """Due Feb 5 and funded by Jan 30's paycheck, unpaid in Feb 13's: still owed."""

    def test_through_every_later_save(self, auth_client, seed_user, seed_periods, kind):
        """Case (c): the repeat goes to the 20th from March, funded on or after it.

        That repeat funds Feb 5 from Feb 13's paycheck, which is open, so the save deleted
        the row and checking read $1,000.00.  Asked of the repeat before the save, the
        rename after it did.
        """
        paying = _paying(seed_user, kind)
        row_id = _left_over(auth_client, seed_periods, paying)
        beside = [_FEB_5, _MAR_20, _APR_20]

        save_edit(auth_client, paying, **_on_the_20th(_ON_OR_AFTER, _MAR_20))
        assert _live_dates(paying) == beside
        assert _checking(seed_user, _FEB_26) == _ONE_PAID

        save_edit(auth_client, paying, name="Renamed")
        kept = row_answering(paying, _FEB_5)
        assert (kept.id, kept.name, kept.pay_period_id) == (
            row_id, "Renamed", seed_periods[3].id,
        )
        assert _checking(seed_user, _FEB_26) == _ONE_PAID

        # Typed over, then followed at a third price: handed back to a pass that keeps it.
        _type_over(auth_client, kept, "130.00")
        _answered(auth_client, paying, _follow(kept), amount="140.00")
        kept = row_answering(paying, _FEB_5)
        assert (kept.id, kept.is_override) == (row_id, False)
        assert price_read_at(kept, _FEB_14) == Decimal("100.00")
        assert _live_dates(paying) == beside
        assert _checking(seed_user, _FEB_26) == _ONE_PAID

    def test_a_next_due_date_in_its_own_month_moves_it(
        self, auth_client, seed_user, seed_periods, kind,
    ):
        """Left over or not, February's bill is the next one due: Feb 20 typed moves it there.

        It is the same row, in Feb 13's paycheck, which holds Feb 20, at $120.00, the price
        from Feb 14: checking ends that paycheck at 1,000 - 120 = $880.00.
        """
        paying = _paying(seed_user, kind)
        row_id = _left_over(auth_client, seed_periods, paying)

        save_edit(auth_client, paying, **_on_the_20th(_CONTAINING))

        assert _live_dates(paying) == [_FEB_20, _MAR_20, _APR_20, _MAY_20]
        moved = row_answering(paying, _FEB_20)
        assert (moved.id, moved.pay_period_id) == (row_id, seed_periods[3].id)
        assert _checking(seed_user, _FEB_26) == Decimal("880.00")

    def test_its_date_and_price_are_its_own(
        self, auth_client, seed_user, seed_periods, kind,
    ):
        """Finding C2: $120.00 on Feb 5, and the repeat goes to every paycheck.

        No paycheck repeat falls on Feb 5, so the row took the payday before it, Jan 30, and
        that day's price.  It is owed for Feb 5 at $120.00, beside Feb 14's at $120.00:
        1,000 - 120 - 120 = $760.00.
        """
        paying = _paying(seed_user, kind)
        _raised_until_today(paying, _FEB_1)
        row_id = _left_over(auth_client, seed_periods, paying)

        save_edit(auth_client, paying, **_every_paycheck_from_today())

        kept = row_answering(paying, _FEB_5)
        assert (kept.id, kept.due_date) == (row_id, _FEB_5)
        assert price_read_at(kept, _FEB_14) == Decimal("120.00")
        assert _live_dates(paying)[:3] == [_FEB_5, _FEB_14, _FEB_27]
        assert _checking(seed_user, _FEB_26) == Decimal("760.00")


    def test_a_date_an_edit_gave_it_since_is_its_own_too(
        self, auth_client, seed_user, seed_periods, kind,
    ):
        """Due the 20th, first funded by Jan 30's paycheck, then by the one covering it.

        The first save dates January's row Jan 20, and the second moves the repeat to the
        25th.  The row keeps the date it has, and its price: $100.00 until Jan 25, $120.00
        after, so checking has paid 100.  On the day it was first given, Jan 30, it is $120.
        """
        paying = _paying(seed_user, kind, date(2026, 1, 20))
        _raised_until_today(paying, date(2026, 1, 25))
        fund_from(paying, _ON_OR_AFTER)
        row_id = _left_over(auth_client, seed_periods, paying, date(2026, 1, 20))

        save_edit(auth_client, paying, recurrence_placement=_placement(_CONTAINING))
        save_edit(auth_client, paying, starts_on="2026-02-25")

        kept = row_answering(paying, date(2026, 1, 20))
        assert (kept.id, kept.due_date, kept.first_due_on) == (
            row_id, date(2026, 1, 20), _JAN_30,
        )
        assert price_read_at(kept, _FEB_14) == Decimal("100.00")
        assert _live_dates(paying)[:2] == [date(2026, 1, 20), date(2026, 2, 25)]
        # Beside Feb 25's $120.00, which Feb 13's paycheck pays: 1,000 - 100 - 120.
        assert _checking(seed_user, _FEB_26) == Decimal("780.00")


class TestTheBooksStillTakeAnOpenPaychecksDate:
    """A date the new account's books hold, in a paycheck still open, is no left-over one."""

    @pytest.mark.usefixtures("seed_periods")
    def test_the_refusal_says_the_pass_would_delete_it(self, auth_client, seed_user):
        """Feb 13's bill moves to an account opened Feb 14: the repeat names it and may not.

        Kept as a date out of the pass's reach, it would be refused for sitting inside that
        opening, a day this save would never have left it on.
        """
        bill = _paying(seed_user, "bill", _FEB_13)
        later = _account_opened_on(seed_user, "Later", _FEB_14)

        page = html.unescape(post_edit(
            auth_client, bill, account_id=str(later.id),
        ).data.decode())

        assert "due 2026-02-13, and Later's books open 2026-02-14" in page
        assert "Its schedule would stop producing that unpaid item" in page


class TestATransferThatNoLongerRepeats:
    """Case (d): "Does not repeat" leaves no repeat to ask, and the row is owed all the same."""

    def test_its_leftover_stays_and_the_page_says_so(
        self, auth_client, seed_user, seed_periods,
    ):
        """Due Jan 30, unpaid in Feb 13's paycheck: every row ahead goes and this one stays."""
        paying = _paying(seed_user, "transfer", _JAN_30)
        row_id = _left_over(auth_client, seed_periods, paying, _JAN_30)

        page = save_edit(auth_client, paying, recurrence_unit="")

        assert paying.recurrence_rule is None
        assert _live_dates(paying) == [_JAN_30]
        kept = row_answering(paying, _JAN_30)
        assert (kept.id, kept.due_date, kept.pay_period_id) == (
            row_id, _JAN_30, seed_periods[3].id,
        )
        assert price_read_at(kept, _FEB_14) == Decimal("100.00")
        assert _checking(seed_user, _FEB_26) == _ONE_PAID
        assert "left over from a paycheck that has ended" in " ".join(
            html.unescape(page).split(),
        )

        save_edit(auth_client, paying, name="Renamed")

        assert row_answering(paying, _JAN_30).id == row_id
        assert _checking(seed_user, _FEB_26) == _ONE_PAID

    def test_it_goes_with_its_transfer_to_a_new_account(
        self, auth_client, seed_user, seed_periods,
    ):
        """The same save sends the transfer to another savings: the kept row goes there."""
        paying = _paying(seed_user, "transfer", _JAN_30)
        _left_over(auth_client, seed_periods, paying, _JAN_30)
        holiday = empty_savings(seed_user, "Holiday")

        save_edit(auth_client, paying, recurrence_unit="", to_account_id=str(holiday.id))

        assert row_answering(paying, _JAN_30).to_account_id == holiday.id
        assert _on_the_card(seed_user, holiday) == Decimal("100.00")

    def test_a_new_account_whose_opening_holds_it_refuses_the_save(
        self, auth_client, seed_user, seed_periods,
    ):
        """That account opened Feb 10, so a Jan 30 payment into it would count twice."""
        paying = _paying(seed_user, "transfer", _JAN_30)
        savings_id = paying.newest_to_account_id
        row_id = _left_over(auth_client, seed_periods, paying, _JAN_30)
        later = _account_opened_on(seed_user, "Later", _FEB_10)

        page = html.unescape(post_edit(
            auth_client, paying, recurrence_unit="", to_account_id=str(later.id),
        ).data.decode())

        assert "This change cannot be saved" in page
        assert "due 2026-01-30, and Later's books open 2026-02-10" in page
        db.session.expire_all()
        assert paying.recurs
        kept = row_answering(paying, _JAN_30)
        assert (kept.id, kept.to_account_id) == (row_id, savings_id)


class TestACardMovesItsDateAndNotTheAnswer:
    """On a card a row is dated from the day it came on, which says nothing of its paycheck."""

    def test_a_leftover_onto_a_card_re_dated_renamed_and_off_it(
        self, auth_client, seed_user, seed_periods,
    ):
        """Feb 5's bill goes onto the card Feb 14 and is due that day there, at $100.00.

        The $120.00 is from Feb 14, and a bill keeps the price of the day its repeat made it
        due, Feb 5 (step#5218's Decision 36): the card owes 100.00 from the day it came on.

        Today's paycheck holds that date, so by its due date it was one the edit could write
        again, and the re-date or the rename after it deleted a charge the card is owed.
        Off the card it is Feb 5's again, at $100.00.
        """
        card = a_visa(seed_user)
        bill = _paying(seed_user, "bill")
        row_id = _left_over(auth_client, seed_periods, bill)

        save_edit(auth_client, bill, account_id=str(card.id))
        assert row_answering(bill, _FEB_5).due_date == _FEB_14
        assert _on_the_card(seed_user, card) == Decimal("-100.00")

        save_edit(auth_client, bill, **_on_the_20th(_ON_OR_AFTER, _MAR_20))
        save_edit(auth_client, bill, name="Renamed")
        kept = row_answering(bill, _FEB_5)
        assert (kept.id, kept.due_date, kept.on_card_from) == (row_id, _FEB_14, _FEB_14)
        assert _on_the_card(seed_user, card) == Decimal("-100.00")

        save_edit(auth_client, bill, account_id=str(seed_user["account"].id))
        kept = row_answering(bill, _FEB_5)
        assert (kept.id, kept.due_date, kept.on_card_from) == (row_id, _FEB_5, None)
        assert price_read_at(kept, _FEB_14) == Decimal("100.00")
        assert _on_the_card(seed_user, card) == Decimal("0.00")
        assert _checking(seed_user, _FEB_26) == _ONE_PAID

    def test_a_leftover_re_dated_and_moved_onto_a_card_in_one_save(
        self, auth_client, seed_user, seed_periods,
    ):
        """The repeat names Feb 5 no more and the card counts its $100.00 from today.

        $100.00 is Feb 5's price, and the $120.00 is from Feb 14 (step#5218's Decision 36).
        """
        card = a_visa(seed_user)
        bill = _paying(seed_user, "bill")
        row_id = _left_over(auth_client, seed_periods, bill)

        save_edit(
            auth_client, bill, account_id=str(card.id),
            **_on_the_20th(_ON_OR_AFTER, _MAR_20),
        )

        kept = row_answering(bill, _FEB_5)
        assert (kept.id, kept.due_date, kept.on_card_from, kept.first_due_on) == (
            row_id, _FEB_14, _FEB_14, _FEB_5,
        )
        assert _on_the_card(seed_user, card) == Decimal("-100.00")

    @pytest.mark.usefixtures("seed_periods")
    def test_a_bill_of_the_open_paycheck_onto_a_card_and_re_dated(
        self, auth_client, seed_user,
    ):
        """Feb 5's, funded by Feb 13's paycheck: on the card, then the 20th, it is one charge."""
        card = a_visa(seed_user)
        bill = _paying(seed_user, "bill")
        fund_from(bill, _ON_OR_AFTER)

        save_edit(auth_client, bill, account_id=str(card.id))
        save_edit(auth_client, bill, **_on_the_20th(_CONTAINING))

        assert _live_dates(bill) == [_FEB_20, _MAR_20, _APR_20, _MAY_20]
        assert _on_the_card(seed_user, card) == Decimal("-100.00")

    def test_a_payment_into_a_card_followed_twice(
        self, auth_client, seed_user, seed_periods,
    ):
        """Feb 5's payment, moved to Feb 13's paycheck, is dated Feb 14 there and held.

        Typed over each time, which is what the save asks about (task#6440).  Followed while
        the repeat goes to the 20th from March, it keeps its place at $115.00, the price from
        today; followed again at $125.00 it still does.  It was deleted, and the card read as
        unpaid.
        """
        card = a_visa(seed_user)
        paying = monthly_transfer(seed_user, card, _FEB_5, price="100.00")
        row = _move(auth_client, row_answering(paying, _FEB_5), seed_periods[3])
        assert (row.due_date, row.first_due_on) == (_FEB_14, _FEB_5)

        _type_over(auth_client, row, "130.00")
        _answered(
            auth_client, paying, _follow(row), amount="115.00",
            **_on_the_20th(_ON_OR_AFTER, _MAR_20),
        )
        kept = row_answering(paying, _FEB_5)
        assert (kept.id, kept.due_date) == (row.id, _FEB_14)
        assert _checking(seed_user, _FEB_26) == Decimal("885.00")
        assert _on_the_card(seed_user, card) == Decimal("115.00")

        _type_over(auth_client, kept, "130.00")
        _answered(auth_client, paying, _follow(kept), amount="125.00")
        assert row_answering(paying, _FEB_5).id == row.id
        assert _checking(seed_user, _FEB_26) == Decimal("875.00")

    def test_a_payment_into_a_card_typed_a_date_of_its_own(
        self, auth_client, seed_user, seed_periods,
    ):
        """The same payment, typed over, with Feb 20 typed for it: due then (**ruling#5860**).

        The first payday on or after Feb 20 is Feb 27, so its $115.00 leaves with that
        paycheck, and checking still holds the $1,000.00 the day before.
        """
        paying = monthly_transfer(seed_user, a_visa(seed_user), _FEB_5, price="100.00")
        row = _move(auth_client, row_answering(paying, _FEB_5), seed_periods[3])
        _type_over(auth_client, row, "130.00")

        _answered(
            auth_client, paying, _follow(row), amount="115.00",
            **_on_the_20th(_ON_OR_AFTER),
        )

        typed = row_answering(paying, _FEB_20)
        assert (typed.id, typed.pay_period_id) == (row.id, seed_periods[4].id)
        assert _checking(seed_user, _FEB_26) == Decimal("1000.00")
        assert _checking(seed_user, _FEB_27) == Decimal("885.00")


class TestAOneTimeItemMadeToRepeat:
    """No repeat wrote its row, so its own date answers until a card moves it."""

    def test_its_leftover_saves_its_day_before_a_card_moves_it(
        self, auth_client, seed_user, seed_periods,
    ):
        """One transfer typed due Feb 5, unpaid in Feb 13's paycheck, then monthly from Feb 20.

        The new repeat names Feb 5 nowhere, and keeps the row.  Sent to the card on Feb 14
        it is due that day, in a paycheck still open, so with Feb 5 saved nowhere the
        rename after it would delete a payment still owed.
        """
        card = a_visa(seed_user)
        response = auth_client.post("/transfers", data={
            "name": "Once",
            "amount": "100.00",
            "from_account_id": seed_user["account"].id,
            "to_account_id": empty_savings(seed_user).id,
            "recurrence_unit": "",
            "start_period_id": str(seed_periods[2].id),
            "category_id": str(seed_user["categories"]["Rent"].id),
        })
        assert response.status_code == 302
        once = db.session.query(TransferTemplate).filter_by(name="Once").one()
        row = db.session.query(Transfer).filter_by(transfer_template_id=once.id).one()
        assert _save(auth_client, row, due_date=_FEB_5.isoformat()).status_code == 200
        row = _move(auth_client, row, seed_periods[3])
        assert (row.occurs_on, row.due_date, row.first_due_on) == (_FEB_5, _FEB_5, None)

        save_edit(
            auth_client, once, interval_n="1",
            recurrence_unit=str(ref_cache.recurrence_unit_id(RecurrenceUnitEnum.MONTH)),
            **_on_the_20th(_ON_OR_AFTER),
        )
        assert row_answering(once, _FEB_5).first_due_on == _FEB_5

        save_edit(auth_client, once, to_account_id=str(card.id))
        assert row_answering(once, _FEB_5).due_date == _FEB_14
        save_edit(auth_client, once, name="Renamed")

        kept = row_answering(once, _FEB_5)
        assert (kept.id, kept.pay_period_id) == (row.id, seed_periods[3].id)
        assert _checking(seed_user, _FEB_26) == _ONE_PAID
