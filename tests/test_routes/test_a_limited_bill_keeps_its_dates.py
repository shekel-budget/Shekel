"""
Shekel Budget App -- a bill limited to so many a month, when a month's paydays change

Step#5216, its task#6398.  "Every paycheck, at most 1 a month" counts the paydays of a month
on the owner's calendar, the ones before their first saved paycheck included once they say
when their paychecks started.  So adding or removing an earlier paycheck, or saving that day,
can make a payday the second of its month where it was the first, and each later bill was
numbered afresh: at the next save every unpaid one moved to its neighbour's date, and one was
owed twice or never.

Paydays are every second Friday from Jan 2 to May 8, or from Jan 16 where a case says so;
today is Feb 1.  Every date is worked by hand.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import PaycheckLineKindEnum
from app.extensions import db
from app.models.transfer_template import TransferTemplate
from app.services import transfer_recurrence
from tests._test_helpers import (
    create_account_of_type,
    make_cadence_rule,
    make_flat_paycheck_line,
    make_salary_profile,
    state_template_price,
)
from tests.oracles.recurrence_baseline import EVERY_PERIOD
from tests.test_routes.test_a_change_of_rhythm import _made
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_a_pay_rebuild_keeps_each_bill import (
    _line,
    _on_its_payday,
    _rebuild,
    _starts,
)
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _edit, _url
from tests.test_routes.test_card_repeating_row_dated_when_it_came_on import _later
from tests.test_routes.test_card_repeating_row_moved import _row_of, _schedule
from tests.test_routes.test_card_row_with_no_date import _held_at

_JAN_16 = date(2026, 1, 16)
_FEB_2 = date(2026, 2, 2)
_FEB_13 = date(2026, 2, 13)
_FEB_27 = date(2026, 2, 27)
_MAR_2 = date(2026, 3, 2)
_MAR_13 = date(2026, 3, 13)
_MAR_27 = date(2026, 3, 27)
_APR_10 = date(2026, 4, 10)
_APR_13 = date(2026, 4, 13)
_APR_24 = date(2026, 4, 24)
_MAY_8 = date(2026, 5, 8)


@pytest.fixture(name="on_feb_1", autouse=True)
def _on_feb_1():
    """Today is Feb 1, inside Jan 30's paycheck."""
    with _held_at(date(2026, 2, 1)):
        yield


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Which engine's rows the case is over."""
    return request.param


@pytest.fixture(name="paychecks")
def _paychecks(seed_periods):
    """The ids of the ten paychecks, Jan 2's first."""
    return [period.id for period in seed_periods]


@pytest.fixture(name="from_jan_16")
def _from_jan_16(auth_client, paychecks):
    """The paychecks from Jan 16's on, Jan 2's removed before there was a bill."""
    _remove_before(auth_client, paychecks[1])
    return paychecks[1:]


def _ok(client, door, **typed):
    """Post *typed* to a pay-periods *door*, which does what it was asked."""
    assert client.post(f"/pay-periods/{door}", data=typed).status_code == 302
    with client.session_transaction() as session:
        said = session.pop("_flashes", [])
    assert [category for category, _message in said] == ["success"], said


def _remove_before(client, paycheck_id):
    """Remove every paycheck before *paycheck_id*'s."""
    _ok(client, "remove-earlier", start_from_period_id=str(paycheck_id))


def _paychecks_started(client, day):
    """Save *day* as when the paychecks started; ``""`` for not said."""
    _ok(client, "history", history_opens_on=day)


def _limited(seed_user, kind, starts_on, limit):
    """A $100.00 *kind* every paycheck from *starts_on*, at most *limit* a month.

    A transfer goes to savings whose balance is of the day before today, so that no paycheck
    a case removes holds it.
    """
    if kind == "bill":
        return _made(seed_user, kind, EVERY_PERIOD, starts_on, "100.00", max_per_month=limit)
    savings = create_account_of_type(
        seed_user, db.session, "Savings", "Savings", anchor_balance=Decimal("0.00"),
    )
    item = TransferTemplate(
        user_id=seed_user["user"].id, name="Rent",
        newest_from_account_id=seed_user["account"].id, newest_to_account_id=savings.id,
    )
    db.session.add(item)
    db.session.flush()
    state_template_price(item, Decimal("100.00"), effective_on=date(2025, 11, 28))
    make_cadence_rule(item, EVERY_PERIOD, starts_on=starts_on, max_per_month=limit)
    db.session.flush()
    transfer_recurrence.generate_for_template(
        item, _schedule(item.user_id), seed_user["scenario"].id,
    )
    db.session.commit()
    return item


@pytest.fixture(name="then", params=["nothing", "a save", "an unarchive", "a rebuild"])
def _then(request, auth_client):
    """What runs over the bills next: each asks the schedule for every date again."""
    def run(item):
        if request.param == "a save":
            _edit(auth_client, item, name="Rent, renamed")
        if request.param == "an unarchive":
            for door in ("archive", "unarchive"):
                assert auth_client.post(f"{_url(item)}/{door}").status_code == 302
        if request.param == "a rebuild":
            _rebuild(auth_client, _FEB_13, num_periods="7")
    return run


class TestAPaydayBeforeTheFirstOne:
    """Paydays from Jan 16, and Jan 2 becomes January's first: Jan 16 is its second."""

    @pytest.fixture(name="add_jan_2", params=["said", "added"])
    def _add_jan_2(self, request, auth_client):
        """The two ways: the paychecks started Jun 1, 2025, or Jan 2's paycheck is added."""
        def run():
            if request.param == "said":
                _paychecks_started(auth_client, "2025-06-01")
            else:
                _ok(auth_client, "earlier", num_periods="1")
        return run

    @pytest.fixture(name="once_a_month", params=["paid", "unpaid"])
    def _once_a_month(self, request, auth_client, seed_user, kind):
        """At most 1 a month from Jan 16, January's paid or not."""
        bill = _limited(seed_user, kind, _JAN_16, 1)
        if request.param == "paid":
            _pay(auth_client, _row_of(bill, _JAN_16))
        return bill

    @pytest.mark.usefixtures("from_jan_16")
    def test_at_most_once_a_month(self, once_a_month, add_jan_2, then):
        """January's is still Jan 16's, and February's is still owed Feb 13."""
        bill = once_a_month
        each = _on_its_payday(
            (1, _JAN_16), (2, _FEB_13), (3, _MAR_13), (4, _APR_10), (5, _MAY_8),
        )
        assert _line(bill) == each

        add_jan_2()
        then(bill)

        assert _line(bill) == each
        assert _starts(bill) == (_FEB_13, 2)

    @pytest.mark.usefixtures("from_jan_16")
    def test_a_limit_it_never_meets_moves_nothing(self, seed_user, kind, add_jan_2):
        """At most 3 a month: Jan 16 and Jan 30 are January's second and third, let through."""
        bill = _limited(seed_user, kind, _JAN_16, 3)

        add_jan_2()

        assert _starts(bill) == (_JAN_16, 1)


class TestThePaycheckBeforeIsRemoved:
    """Jan 2's or Jan 16's paycheck goes, and the bills after it keep their dates."""

    def test_the_third_payday_becomes_the_second(
        self, auth_client, seed_user, paychecks, kind, then,
    ):
        """At most 2 a month: Jan 30 had none and has none, though Jan 16 is the first now."""
        bill = _limited(seed_user, kind, date(2026, 1, 2), 2)
        left = _on_its_payday(
            (2, _JAN_16), (3, _FEB_13), (4, _FEB_27), (5, _MAR_13), (6, _MAR_27),
            (7, _APR_10), (8, _APR_24), (9, _MAY_8),
        )
        assert _line(bill)[1:] == left

        _remove_before(auth_client, paychecks[1])
        then(bill)

        assert _line(bill) == left
        assert _starts(bill) == (_FEB_13, 3)

    def test_the_paychecks_are_known_to_reach_further_back(
        self, auth_client, seed_user, from_jan_16, kind, then,
    ):
        """At most 1 a month from Feb 13, and Jan 16's goes: February's is owed once."""
        _paychecks_started(auth_client, "2025-06-01")
        bill = _limited(seed_user, kind, _JAN_16, 1)
        each = _on_its_payday((1, _FEB_13), (2, _MAR_13), (3, _APR_10), (4, _MAY_8))
        assert _line(bill) == each

        _remove_before(auth_client, from_jan_16[1])
        then(bill)

        assert _line(bill) == each
        assert _starts(bill) == (_FEB_13, 1)


@pytest.mark.usefixtures("from_jan_16")
def test_the_day_the_paychecks_started_taken_back(auth_client, seed_user, kind, then):
    """Not said again: Jan 16 is January's first, and a bill made without one gets none."""
    _paychecks_started(auth_client, "2025-06-01")
    bill = _limited(seed_user, kind, _JAN_16, 1)
    each = _on_its_payday((1, _FEB_13), (2, _MAR_13), (3, _APR_10), (4, _MAY_8))

    _paychecks_started(auth_client, "")
    then(bill)

    assert _line(bill) == each


def test_one_yet_to_start_comes_in_its_own_month(auth_client, seed_user, seed_periods, kind):
    """At most 1 a month from Feb 13, and Jan 30 becomes Feb 2: February's is due that day.

    Feb 13 is Feb 16 now, February's second.  Started on the next first, Mar 2, February's
    $100.00 would never be owed.
    """
    assert seed_periods
    with _later(auth_client, date(2026, 1, 20)):
        bill = _limited(seed_user, kind, _FEB_13, 1)

        _rebuild(auth_client, _FEB_2)

    assert _line(bill) == _on_its_payday((1, _FEB_2), (2, _MAR_2), (3, _APR_13))


class TestAPaycheckLine:
    """A deduction has no bill: the paychecks it comes from are counted again each time."""

    @pytest.fixture(name="dues")
    def _dues(self, seed_user, seed_periods):
        """Union dues of $20.00 every paycheck from *starts_on*, at most *limit* a month."""
        assert seed_periods

        def made(starts_on, limit):
            profile = make_salary_profile(seed_user, db.session, name="Day Job")
            db.session.flush()
            line = make_flat_paycheck_line(
                profile, "Union dues", "20.00", PaycheckLineKindEnum.POST_TAX_DEDUCTION,
            )
            make_cadence_rule(line, EVERY_PERIOD, starts_on=starts_on, max_per_month=limit)
            db.session.commit()
            return line
        return made

    @pytest.mark.usefixtures("from_jan_16")
    def test_it_starts_where_it_did_whatever_day_is_said(self, auth_client, dues):
        """So the right day saved after a wrong one brings January's back."""
        line = dues(_JAN_16, 1)

        for day in ("2025-06-01", ""):
            _paychecks_started(auth_client, day)
            assert _starts(line) == (_JAN_16, 1)

    def test_the_paycheck_it_starts_in_is_removed(self, auth_client, paychecks, dues):
        """From Jan 2, at most 2 a month: from Jan 16 now, which it is still taken from."""
        line = dues(date(2026, 1, 2), 2)

        _remove_before(auth_client, paychecks[1])

        assert _starts(line) == (_JAN_16, 2)
