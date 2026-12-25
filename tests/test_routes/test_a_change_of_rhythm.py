"""
Shekel Budget App -- a bill made to repeat at another rhythm starts it after the current month

Step#5216, its task#5691 (**ruling#5684**).  How often a bill repeats changed by its edit
form ends the old schedule: what is paid or still due covers its month, the new schedule's
first date is the first after it, and the old one's later unpaid bills go.  Before, each old
bill moved to a new date at its own place, so January's rent became one paycheck's payment
and February's the next one's.

**The list is read before each save and graded against the rows after it** (:func:`_change`),
so every case says the page shows what the save does.

Paydays are every second Friday from Nov 28, 2025 (Dec 12, Dec 26, Jan 9, Jan 23, Feb 6,
Feb 20, Mar 6, Mar 20, Apr 3, Apr 17, May 1, May 15) to May 29, 2026: the ruling's own.
Every figure is worked by hand from the ruling and from the card's Decision on this task.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import RecurrenceUnitEnum, TxnTypeEnum
from app.extensions import db
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.services import recurrence_engine, transfer_recurrence
from app.services.new_rhythm import end_the_old_line
from app.services.recurrence import recurrence_spec
from tests._test_helpers import (
    leftover_answer_for,
    make_cadence_rule,
    rebuild_calendar,
    state_template_price,
)
from tests.oracles.recurrence_baseline import ANNUAL, EVERY_PERIOD, MONTHLY
from tests.test_routes._coming_dates_list import listed_by
from tests.test_routes._statement_forms import form_fields
from tests.test_routes.test_a_line_re_dated import _pay, _rows
from tests.test_routes.test_an_answer_takes_the_whole_edit import (
    _answered,
    _delete,
    _follow,
    _savings,
    _type_over,
)
from tests.test_routes.test_an_edit_keeps_a_leftover_row import (
    _edit,
    _live_dates,
    _saved,
    _url,
)
from tests.test_routes.test_card_repeating_row_dated_when_it_came_on import _later
from tests.test_routes.test_card_repeating_row_moved import _reads, _row_of, _schedule

_DEC_1 = date(2025, 12, 1)
_DEC_10 = date(2025, 12, 10)
_DEC_15 = date(2025, 12, 15)
_JAN_1 = date(2026, 1, 1)
_JAN_9 = date(2026, 1, 9)
_JAN_23 = date(2026, 1, 23)
_FEB_1 = date(2026, 2, 1)
_FEB_6 = date(2026, 2, 6)
_FEB_20 = date(2026, 2, 20)
_FEB_21 = date(2026, 2, 21)
_FEB_25 = date(2026, 2, 25)
_MAR_6 = date(2026, 3, 6)
_MAR_20 = date(2026, 3, 20)
_MAR_25 = date(2026, 3, 25)
_APR_25 = date(2026, 4, 25)
_MAY_25 = date(2026, 5, 25)
_JUN_15 = date(2026, 6, 15)

_LAST_PAID_FOR_DAY = date(2026, 6, 11)

_EVERY_PAYCHECK = RecurrenceUnitEnum.PERIOD
_EVERY_MONTH = RecurrenceUnitEnum.MONTH


@pytest.fixture(name="paydays", autouse=True)
def _paydays(seed_user):
    """The ruling's paydays: every second Friday, Nov 28, 2025 to May 29, 2026."""
    return rebuild_calendar(seed_user["user"].id, date(2025, 11, 28), 14, 14)


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Whose edit form the case is over."""
    return request.param


def _made(seed_user, kind, cadence, starts_on, price, **rule):
    """A *kind* repeating at *cadence* from *starts_on* at *price*, its rows generated.

    *rule* is anything else the rule states (``make_cadence_rule``).
    """
    if kind == "transfer":
        definition = TransferTemplate(
            user_id=seed_user["user"].id, name="Rent",
            from_account_id=seed_user["account"].id, to_account_id=_savings(seed_user).id,
        )
        engine = transfer_recurrence
    else:
        definition = TransactionTemplate(
            user_id=seed_user["user"].id, name="Rent",
            account_id=seed_user["account"].id,
            category_id=seed_user["categories"]["Rent"].id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            leftover_answer_id=leftover_answer_for(),
        )
        engine = recurrence_engine
    db.session.add(definition)
    db.session.flush()
    state_template_price(definition, Decimal(price), effective_on=date(2025, 11, 28))
    make_cadence_rule(definition, cadence, starts_on=starts_on, **rule)
    db.session.flush()
    engine.generate_for_template(
        definition, _schedule(definition.user_id), seed_user["scenario"].id,
    )
    db.session.commit()
    return definition


def _repeats(unit, interval_n=1):
    """What the form posts for a repeat every *interval_n* *unit*."""
    return {
        "recurrence_unit": str(ref_cache.recurrence_unit_id(unit)),
        "interval_n": str(interval_n),
    }


def _taken_over(definition, place, day):
    """End *definition*'s line where a rule written to start at *place*, on *day*, does."""
    rule = definition.recurrence_rule
    rule.newest.from_place, rule.newest.starts_on = place, day
    end_the_old_line(definition)


def _still_to_pay(definition):
    """The date of each live unpaid row of *definition*, in order."""
    return sorted(
        row.occurs_on for row in _rows(definition).values()
        if not row.is_deleted and not row.status.is_settled
    )


def _listed_and_saved(client, definition, **typed):
    """Save *definition*'s edit with *typed* and return the list read before it."""
    listed = listed_by(client, definition, **typed)
    assert listed.refusal is None
    _saved(client, definition, **typed)
    return listed


def _change(client, definition, **typed):
    """Save *definition*'s edit with *typed*, its list read first; return that list.

    The list says what the save leaves to pay: every date of it the saved paychecks reach.
    """
    listed = _listed_and_saved(client, definition, **typed)
    left = _still_to_pay(definition)
    shown = [
        one.due_after for one in listed.still_due if one.due_after <= _LAST_PAID_FOR_DAY
    ]
    assert left[:len(shown)] == shown
    assert shown
    return listed


def _starts(definition):
    """``(first date, its place)`` of *definition*'s schedule as stored, read fresh."""
    db.session.expire_all()
    rule = definition.recurrence_rule
    return rule.newest.starts_on, rule.newest.from_place


def _places(definition):
    """``{place: date}`` of each live row of *definition*."""
    return {
        row.place_in_line: row.occurs_on for row in _rows(definition).values()
        if not row.is_deleted
    }


class TestTheRulingsTwoCases:
    """ruling#5684, through the real page."""

    def test_monthly_rent_made_every_paycheck(self, auth_client, seed_user, kind):
        """Rent of $1,200.00 paid Dec 1, made $600.00 every paycheck on Dec 10: Jan 9 first.

        December's rent covers December, so Dec 12 and Dec 26 owe nothing.  Through Jan 23:
        1,200 + 600 + 600 = $2,400.00.
        """
        rent = _made(seed_user, kind, MONTHLY, _DEC_1, "1200.00")
        with _later(auth_client, _DEC_10):
            _pay(auth_client, _row_of(rent, _DEC_1))

            _change(auth_client, rent, amount="600.00", **_repeats(_EVERY_PAYCHECK))

            assert _live_dates(rent)[:4] == [_DEC_1, _JAN_9, _JAN_23, _FEB_6]
            assert sum(
                _reads(_row_of(rent, day), _DEC_10) for day in (_DEC_1, _JAN_9, _JAN_23)
            ) == Decimal("2400.00")
            assert _places(rent)[1] == _DEC_1
            assert _places(rent)[2] == _JAN_9

            _saved(auth_client, rent, name="Rent, by the paycheck")

            assert _live_dates(rent)[:4] == [_DEC_1, _JAN_9, _JAN_23, _FEB_6]

    @pytest.mark.parametrize("typed", [date(2026, 1, 25), _MAR_25], ids=[
        "a 25th gone by", "the date it proposes",
    ])
    def test_every_paycheck_made_monthly(self, auth_client, seed_user, kind, typed):
        """$100.00 paid Feb 6 and Feb 20, made $200.00 on the 25th on Feb 21: Mar 25 first.

        February costs 100 + 100 = $200.00.  "The 25th" said by a date gone by proposes
        Mar 25, and typing Mar 25 is the same edit.
        """
        paying = _made(seed_user, kind, EVERY_PERIOD, _FEB_6, "100.00")
        with _later(auth_client, _FEB_21):
            for day in (_FEB_6, _FEB_20):
                _pay(auth_client, _row_of(paying, day))

            _change(
                auth_client, paying, amount="200.00", starts_on=typed.isoformat(),
                **_repeats(_EVERY_MONTH),
            )

            assert _live_dates(paying) == [_FEB_6, _FEB_20, _MAR_25, _APR_25, _MAY_25]
            assert _places(paying) == {
                1: _FEB_6, 2: _FEB_20, 3: _MAR_25, 4: _APR_25, 5: _MAY_25,
            }
            assert _reads(_row_of(paying, _MAR_25), _FEB_21) == Decimal("200.00")

    def test_the_owner_may_start_it_sooner(self, auth_client, seed_user, kind):
        """The same edit with Feb 25 typed on Feb 21: a date ahead is the first, as typed."""
        paying = _made(seed_user, kind, EVERY_PERIOD, _FEB_6, "100.00")
        with _later(auth_client, _FEB_21):
            for day in (_FEB_6, _FEB_20):
                _pay(auth_client, _row_of(paying, day))

            _change(
                auth_client, paying, starts_on=_FEB_25.isoformat(),
                **_repeats(_EVERY_MONTH),
            )

            assert _live_dates(paying) == [
                _FEB_6, _FEB_20, _FEB_25, _MAR_25, _APR_25, _MAY_25,
            ]


class TestWhatStaysDue:
    """An old bill still due covers its own days, and the new schedule starts after them."""

    def test_a_paycheck_later_this_month(self, auth_client, seed_user, kind):
        """Mar 6 paid, Mar 20 not, made monthly on the 25th on Mar 10: Mar 20, then Apr 25.

        "After the current month": Mar 25 as well would have March pay twice over.
        """
        paying = _made(seed_user, kind, EVERY_PERIOD, _MAR_6, "100.00")
        with _later(auth_client, date(2026, 3, 10)):
            _pay(auth_client, _row_of(paying, _MAR_6))

            _change(
                auth_client, paying, starts_on="2026-02-25", **_repeats(_EVERY_MONTH),
            )

            assert _live_dates(paying) == [_MAR_6, _MAR_20, _APR_25, _MAY_25]
            assert _places(paying) == {1: _MAR_6, 2: _MAR_20, 3: _APR_25, 4: _MAY_25}

    def test_a_yearly_bill_is_not_lost_to_a_month_typed_after_it(
        self, auth_client, seed_user, kind,
    ):
        """Yearly, due Dec 15 and unpaid, made monthly from Mar 1 on Dec 10: both are owed."""
        yearly = _made(seed_user, kind, ANNUAL, _DEC_15, "1200.00")
        with _later(auth_client, _DEC_10):
            _change(
                auth_client, yearly, starts_on="2026-03-01", **_repeats(_EVERY_MONTH),
            )

        assert _live_dates(yearly) == [
            _DEC_15, date(2026, 3, 1), date(2026, 4, 1), date(2026, 5, 1),
            date(2026, 6, 1),
        ]

    def test_a_date_typed_in_the_month_it_covers_replaces_it(
        self, auth_client, seed_user, kind,
    ):
        """Rent due Feb 1, unpaid, every paycheck from Feb 6 typed on Jan 25: Feb 6 pays it.

        January's is paid.  Feb 6 is February's first payday, so February is $600.00 twice.
        """
        rent = _made(seed_user, kind, MONTHLY, _JAN_1, "1200.00")
        with _later(auth_client, date(2026, 1, 25)):
            _pay(auth_client, _row_of(rent, _JAN_1))

            _change(
                auth_client, rent, amount="600.00", starts_on=_FEB_6.isoformat(),
                **_repeats(_EVERY_PAYCHECK),
            )

            assert _live_dates(rent)[:4] == [_JAN_1, _FEB_6, _FEB_20, _MAR_6]

    def test_a_deleted_one_holds_nothing_back(self, auth_client, seed_user, kind):
        """December paid and January's rent deleted: the first is still Jan 9, and is owed."""
        rent = _made(seed_user, kind, MONTHLY, _DEC_1, "1200.00")
        with _later(auth_client, _DEC_10):
            _pay(auth_client, _row_of(rent, _DEC_1))
            _delete(auth_client, _row_of(rent, _JAN_1))

            _change(auth_client, rent, **_repeats(_EVERY_PAYCHECK))

            assert _live_dates(rent)[:3] == [_DEC_1, _JAN_9, _JAN_23]


class TestABillThePaychecksDoNotReachYet:
    """Yearly, due Jun 15, 2026: past the last saved paycheck, which ends Jun 11, so no row."""

    def test_the_new_schedule_starts_with_it(self, auth_client, seed_user, kind):
        """Made monthly on May 31 with no date typed: Jun 15, not Jun 15 of next year."""
        yearly = _made(seed_user, kind, ANNUAL, _JUN_15, "1200.00")
        with _later(auth_client, date(2026, 5, 31)):
            listed = _listed_and_saved(auth_client, yearly, **_repeats(_EVERY_MONTH))

            assert [one.due_after for one in listed.dates[:2]] == [
                _JUN_15, date(2026, 7, 15),
            ]
            assert _starts(yearly) == (_JUN_15, 1)

    def test_a_date_typed_past_it_is_refused(self, auth_client, seed_user, kind):
        """Monthly from Aug 1 typed: Jun 15's would never be planned, so the save says so."""
        yearly = _made(seed_user, kind, ANNUAL, _JUN_15, "1200.00")
        with _later(auth_client, date(2026, 5, 31)):
            listed = listed_by(
                auth_client, yearly, starts_on="2026-08-01", **_repeats(_EVERY_MONTH),
            )

            assert listed.refusal is not None
            assert "Aug 1, 2026 is too far ahead: Jun 15, 2026" in listed.refusal
            page = _edit(
                auth_client, yearly, starts_on="2026-08-01", **_repeats(_EVERY_MONTH),
            )
            assert "too far ahead" in page.data.decode()
            assert _starts(yearly) == (_JUN_15, 1)


class TestStartingWithABillStillDue:
    """With no date typed, the list offers each bill still to be paid."""

    def test_the_yearly_bill_is_the_first_monthly_one(self, auth_client, seed_user, kind):
        """Yearly, due Dec 15, made monthly: Dec 15 of next year, or this one by its dot."""
        yearly = _made(seed_user, kind, ANNUAL, _DEC_15, "1200.00")
        with _later(auth_client, _DEC_10):
            listed = listed_by(auth_client, yearly, **_repeats(_EVERY_MONTH))

            assert "does the new schedule start with?" in listed.title
            assert (listed.dots, listed.marked) == ([1, 2], [2])
            assert [one.due_after for one in listed.dates[:2]] == [
                _DEC_15, date(2026, 12, 15),
            ]

            _change(
                auth_client, yearly, next_due_taken_by="1", **_repeats(_EVERY_MONTH),
            )

        assert _live_dates(yearly) == [
            date(2025, 12, 15), date(2026, 1, 15), date(2026, 2, 15), date(2026, 3, 15),
            date(2026, 4, 15), date(2026, 5, 15),
        ]


    def test_a_pick_that_can_no_longer_start_it_is_refused(
        self, auth_client, seed_user, kind,
    ):
        """Dec 15's picked, then paid in another tab: a sentence, and nothing is saved.

        The form's date is left out, as a locked box posts it, so the sentence names the
        date proposed: with Dec 15's paid for the year, Dec 15, 2026.
        """
        yearly = _made(seed_user, kind, ANNUAL, _DEC_15, "1200.00")
        with _later(auth_client, _DEC_10):
            page = auth_client.get(f"{_url(yearly)}/edit").data.decode()
            _pay(auth_client, _row_of(yearly, _DEC_15))
            payload = {
                name: value for name, value in form_fields(page, _url(yearly))
                if name != "starts_on"
            } | {"next_due_taken_by": "1", **_repeats(_EVERY_MONTH)}

            response = auth_client.post(
                _url(yearly), data=payload, follow_redirects=True,
            )

            assert response.status_code == 200
            assert "be the one due Dec 15, 2026" in response.data.decode()
            assert _live_dates(yearly) == [_DEC_15]
            db.session.refresh(yearly.recurrence_rule)
            assert recurrence_spec(yearly.recurrence_rule).unit is RecurrenceUnitEnum.YEAR


class TestTheOldBillsLeaveTheLine:
    """What was done to an old bill was not done to the new schedule's."""

    def test_a_typed_price_is_asked_about_and_never_carried(
        self, auth_client, seed_user, kind,
    ):
        """February's rent typed as $1,250.00, then $600.00 every paycheck: Feb 1 is asked about.

        Followed, it goes, and no paycheck's payment reads $1,250.00.
        """
        rent = _made(seed_user, kind, MONTHLY, _DEC_1, "1200.00")
        with _later(auth_client, _DEC_10):
            _pay(auth_client, _row_of(rent, _DEC_1))
            february = _row_of(rent, _FEB_1)
            _type_over(auth_client, february, "1250.00")

            _answered(
                auth_client, rent, _follow(february), amount="600.00",
                **_repeats(_EVERY_PAYCHECK),
            )

            assert _live_dates(rent)[:4] == [_DEC_1, _JAN_9, _JAN_23, _FEB_6]
            assert {
                _reads(_row_of(rent, day), _DEC_10) for day in _live_dates(rent)[1:]
            } == {Decimal("600.00")}

    def test_one_kept_stays_beside_the_new_ones(self, auth_client, seed_user, kind):
        """The same edit answered "keep": Feb 1 stays, $1,250.00, and takes no paycheck's place."""
        rent = _made(seed_user, kind, MONTHLY, _DEC_1, "1200.00")
        with _later(auth_client, _DEC_10):
            _pay(auth_client, _row_of(rent, _DEC_1))
            february = _row_of(rent, _FEB_1)
            _type_over(auth_client, february, "1250.00")

            _answered(
                auth_client, rent, {f"conflict_decision_{february.id}": "keep"},
                amount="600.00", **_repeats(_EVERY_PAYCHECK),
            )

            assert _live_dates(rent)[:5] == [_DEC_1, _JAN_9, _JAN_23, _FEB_1, _FEB_6]
            assert [
                _reads(_row_of(rent, day), _DEC_10) for day in (_JAN_23, _FEB_1, _FEB_6)
            ] == [Decimal("600.00"), Decimal("1250.00"), Decimal("600.00")]

    def test_two_bills_on_one_date_both_leave(self, seed_user):
        """Two live rows of one bill due Feb 1, at places 3 and 4: neither keeps its place.

        A date typed for a later one can put two there, each a real bill (task#6406).
        """
        rent = _made(seed_user, "bill", MONTHLY, _DEC_1, "1200.00")
        march = _row_of(rent, date(2026, 3, 1))
        march.occurs_on = _FEB_1
        db.session.commit()

        _taken_over(rent, 3, _FEB_1)
        db.session.commit()

        assert [
            row.place_in_line for row in _rows(rent).values() if row.occurs_on == _FEB_1
        ] == [None] * 2
        assert [
            row.place_in_line for row in _rows(rent).values() if row.occurs_on > _FEB_1
        ] == [None] * 3
