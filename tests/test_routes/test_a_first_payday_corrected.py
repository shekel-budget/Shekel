"""
Shekel Budget App -- the first payday corrected, with no paycheck kept

Step#5216, its task#6397.  A new owner who typed the wrong first payday corrects it by
"Reset entire schedule", or by a rebuild from before the first paycheck has started.  No
payday is kept to count from, so each bill's start went to the first new payday on or after it:
with Jan 2 corrected to Dec 30, a bill and an income of every paycheck started Jan 13, and the
first paycheck had neither.  Now the paycheck both schedules have says where to count from
(``payday_move.PaydayMove.same_paycheck``).

Paydays are every second Friday from Jan 2 to May 8; today is Dec 28, 2025.  Every date is
worked by hand.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import PaycheckLineKindEnum, TxnTypeEnum
from app.extensions import db
from app.models.pay_era import PayEra
from app.services.recurrence import EndsOnDate
from tests._test_helpers import (
    make_cadence_rule,
    make_flat_paycheck_line,
    make_salary_profile,
    restate_account_opening,
    shift_form_value,
)
from tests.oracles.recurrence_baseline import EVERY_PERIOD
from tests.test_routes.test_a_change_of_rhythm import _made, _starts
from tests.test_routes.test_a_line_re_dated import _re_date
from tests.test_routes.test_a_pay_rebuild_keeps_each_bill import _line, _on_its_payday
from tests.test_routes.test_an_answer_takes_the_whole_edit import _type_over
from tests.test_routes.test_card_repeating_row_dated_when_it_came_on import _later
from tests.test_routes.test_card_repeating_row_moved import _row_of
from tests.test_routes.test_card_row_with_no_date import _held_at

_DEC_5 = date(2025, 12, 5)
_DEC_25 = date(2025, 12, 25)
_DEC_28 = date(2025, 12, 28)
_DEC_30 = date(2025, 12, 30)
_JAN_1 = date(2026, 1, 1)
_JAN_2 = date(2026, 1, 2)
_JAN_5 = date(2026, 1, 5)
_JAN_6 = date(2026, 1, 6)
_JAN_8 = date(2026, 1, 8)
_JAN_13 = date(2026, 1, 13)
_JAN_15 = date(2026, 1, 15)
_JAN_16 = date(2026, 1, 16)
_JAN_19 = date(2026, 1, 19)
_JAN_22 = date(2026, 1, 22)
_JAN_30 = date(2026, 1, 30)
_FEB_2 = date(2026, 2, 2)
_FEB_5 = date(2026, 2, 5)
_FEB_13 = date(2026, 2, 13)
_FEB_16 = date(2026, 2, 16)

pytestmark = pytest.mark.usefixtures("seed_periods")


@pytest.fixture(name="on_dec_28", autouse=True)
def _on_dec_28(auth_client):
    """Today is Dec 28, before the first paycheck starts."""
    with _later(auth_client, _DEC_28):
        yield


@pytest.fixture(name="door", params=["reset", "regenerate"])
def _door(request):
    """Which of the two pages rebuilds the whole schedule."""
    return request.param


@pytest.fixture(name="kind", params=["bill", "income", "transfer"])
def _kind(request):
    """What repeats: each is moved by the same rule."""
    return request.param


def _by_paycheck(seed_user, kind, starts_on):
    """A $100.00 *kind* every paycheck from *starts_on*, generated and committed.

    Made on Jan 2: the savings account a transfer goes to states its balance that day, and
    its books opened before every payday here.
    """
    with _held_at(_JAN_2):
        item = _made(
            seed_user, "transfer" if kind == "transfer" else "bill", EVERY_PERIOD, starts_on,
            "100.00",
        )
        if kind == "transfer":
            restate_account_opening(db.session, item.newest_to_account, date(2025, 11, 1))
            db.session.commit()
    if kind == "income":
        item.transaction_type_id = ref_cache.txn_type_id(TxnTypeEnum.INCOME)
        db.session.commit()
    return item


def _post(client, door, first, **typed):
    """Rebuild the whole schedule from *first*: ten paychecks, 14 days apart unless *typed*."""
    return client.post(f"/pay-periods/{door}", data={
        "new_start_date": first.isoformat(), "num_periods": "10",
        "cadence_kind": "fixed_days", "cadence_days": "14", "shift": shift_form_value(),
        **({"confirm": "true"} if door == "reset" else {}), **typed,
    })


def _corrected(client, door, first, **typed):
    """:func:`_post`, which goes ahead without asking anything."""
    assert _post(client, door, first, **typed).status_code == 302


@pytest.mark.parametrize("dates", [
    # The first paycheck's own stays the first paycheck's, a day earlier or eight.
    (_JAN_2, _JAN_1, [_JAN_1, _JAN_15]),
    (_JAN_2, _DEC_30, [_DEC_30, _JAN_13]),
    (_JAN_2, _DEC_25, [_DEC_25, _JAN_8]),
    # The same paydays going further back: Jan 2 never moved.
    (_JAN_2, _DEC_5, [_JAN_2, _JAN_16]),
    # Later: it opens with the schedule, and Jan 30, the third payday, is the third still.
    (_JAN_2, _JAN_5, [_JAN_5, _JAN_19]),
    (_JAN_30, _JAN_5, [_FEB_2, _FEB_16]),
    (_JAN_30, _DEC_25, [_JAN_22, _FEB_5]),
    # The same paydays opening later: Jan 30 never moved.
    (_JAN_30, _JAN_16, [_JAN_30, _FEB_13]),
])
def test_each_starts_in_the_paycheck_that_was_its_own(
    auth_client, seed_user, door, kind, dates,
):
    """From the first of *dates*, the first payday made the second: its first two are the third."""
    starts, first, now = dates
    item = _by_paycheck(seed_user, kind, starts)

    _corrected(auth_client, door, first)

    assert _line(item)[:2] == _on_its_payday(*enumerate(now, start=1))


def test_a_paycheck_line_starts_there_too(auth_client, seed_user, door):
    """Union dues of every paycheck from Jan 2, which have no row: from Dec 30 now."""
    profile = make_salary_profile(seed_user, db.session, name="Day Job")
    db.session.flush()
    line = make_flat_paycheck_line(
        profile, "Union dues", "20.00", PaycheckLineKindEnum.POST_TAX_DEDUCTION,
    )
    make_cadence_rule(line, EVERY_PERIOD, starts_on=_JAN_2)
    db.session.commit()

    _corrected(auth_client, door, _DEC_30)

    assert _starts(line) == (_DEC_30, 1)


def test_a_bill_kept_by_the_rebuild_keeps_what_was_typed(auth_client, seed_user):
    """Jan 30's typed as $75.00 is the third paycheck's still, Jan 27's."""
    bill = _by_paycheck(seed_user, "bill", _JAN_2)
    _type_over(auth_client, _row_of(bill, _JAN_30), "75.00")

    _corrected(auth_client, "regenerate", _DEC_30)

    third = _row_of(bill, date(2026, 1, 27))
    assert (third.place_in_line, third.estimated_amount) == (3, Decimal("75.00"))


@pytest.mark.parametrize(("starts", "now"), [
    # The first paycheck is still the first; Jan 30 waits for the next payday, Feb 3.
    (_JAN_2, [_DEC_30, _JAN_6]), (_JAN_30, [date(2026, 2, 3), date(2026, 2, 10)]),
])
def test_paid_every_week_instead(auth_client, seed_user, door, starts, now):
    """Dec 30, Jan 6, Jan 13...: past the first one no paycheck is another's."""
    item = _by_paycheck(seed_user, "bill", starts)

    _corrected(auth_client, door, _DEC_30, cadence_days="7")

    assert _line(item)[:2] == _on_its_payday(*enumerate(now, start=1))


@pytest.mark.parametrize(("first", "end"), [(_JAN_5, _JAN_5), (_DEC_30, _JAN_2)])
def test_one_that_ends_after_its_first_is_still_due_once(
    auth_client, seed_user, door, first, end,
):
    """Due Jan 2 and ending that day: due Jan 5 it ends Jan 5, and due Dec 30 it ends Jan 2."""
    item = _by_paycheck(seed_user, "bill", _JAN_2)
    _re_date(item, _JAN_2, 1, end_bound=EndsOnDate(on=_JAN_2))

    _corrected(auth_client, door, first)

    assert item.recurrence_rule.end_date == end
    assert [day for _place, day, _payday in _line(item)] == [first]


def test_a_schedule_the_app_cannot_read_is_still_reset(auth_client, seed_user):
    """Its one era gone, no old payday says where Jan 2 stood: the next one on is Jan 13."""
    item = _by_paycheck(seed_user, "bill", _JAN_2)
    db.session.query(PayEra).filter_by(user_id=seed_user["user"].id).delete()
    db.session.commit()

    _corrected(auth_client, "reset", _DEC_30)

    assert _line(item)[0] == (1, _JAN_13, _JAN_13)
