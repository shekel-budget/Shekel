"""
Shekel Budget App -- a row moves to its place's new date, today or later

Step#5216, its task#5689.  A schedule's line is its occurrences in order and a row is known
by its place in it, so a change of when the bills fall due re-dates the same bills
(**ruling#5682**): the maintain pass moves each unpaid row to the date its place now has,
only where that date is today or later (**ruling#5204**).  What it replaced retired every row
of a changed schedule and wrote its dates again, which lost an unpaid month whose new day had
passed (finding#1565) and owed a paid or deleted one a second time (finding#5196).

Paydays are Jan 2, Jan 16, Jan 30, Feb 13, Feb 27, Mar 13, Mar 27, Apr 10, Apr 24 and May 8,
whose paycheck ends May 21; today is Feb 16.  Each case states the rule's new date and the
place it belongs to, as an edit does, runs the pass and reads the rows, over a $100.00 bill
and over a transfer to savings.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import recurrence_engine, transfer_recurrence
from app.services.balance_at import BalanceContext
from app.services.deleted_month_return import bring_back, months_to_bring_back
from app.services.definition_unarchive import own_books_day
from app.services.pay_calendar import calendar_for
from app.services.period_population import populate_periods_from_active_templates
from app.services.recurrence import (
    NEVER_ENDS,
    EndsAfterOccurrences,
    reauthor_rule,
    recurrence_spec,
)
from app.services.use_the_template import PassAhead, restored_by_use
from app.utils.books_boundary import BooksDay
from app.utils.leftover import EnvelopePaychecks
from tests._test_helpers import months_deleted
from tests.test_routes.test_an_answer_takes_the_whole_edit import (
    _delete,
    _savings,
    _type_over,
)
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _edit
from tests.test_routes.test_card_repeating_row_moved import (
    _bill,
    _move,
    _regenerate,
    _row_of,
    _schedule,
    _standing,
)
from tests.test_routes.test_card_row_with_no_date import _held_at
from tests.test_routes.test_definition_edit_strands_no_row import _account_opened_on

_JAN_25 = date(2026, 1, 25)
_FEB_1 = date(2026, 2, 1)
_FEB_10 = date(2026, 2, 10)
_FEB_13 = date(2026, 2, 13)
_FEB_16 = date(2026, 2, 16)
_FEB_18 = date(2026, 2, 18)
_FEB_25 = date(2026, 2, 25)
_MAR_1 = date(2026, 3, 1)
_MAR_10 = date(2026, 3, 10)
_MAR_25 = date(2026, 3, 25)
_APR_10 = date(2026, 4, 10)
_APR_20 = date(2026, 4, 20)
_APR_25 = date(2026, 4, 25)
_MAY_10 = date(2026, 5, 10)
_MAY_20 = date(2026, 5, 20)


@pytest.fixture(name="on_feb_16", autouse=True)
def _on_feb_16():
    """Today is Feb 16, inside Feb 13's paycheck."""
    with _held_at(_FEB_16):
        yield


@pytest.fixture(name="kind", params=["bill", "transfer"])
def _kind(request):
    """Which engine's rows the case is over."""
    return request.param


def _monthly(seed_user, kind, first):
    """A $100.00 *kind* every month from *first*, its rows generated and committed."""
    if kind == "transfer":
        return _standing(seed_user, _savings(seed_user), first, price="100.00")
    return _bill(seed_user, seed_user["account"], first)


def _re_date(definition, starts_on, place, **changed):
    """State *starts_on* as the date of *place*, as an edit of the schedule does."""
    rule = definition.recurrence_rule
    reauthor_rule(
        rule,
        replace(
            recurrence_spec(rule), starts_on=starts_on, starts_at_place=place,
            **changed,
        ),
        calendar_for(definition.user_id),
    )
    db.session.commit()


def _rows(definition):
    """Every row of *definition*, a deleted one too, by its id."""
    model, link = (
        (Transfer, Transfer.transfer_template_id)
        if isinstance(definition, TransferTemplate)
        else (Transaction, Transaction.template_id)
    )
    db.session.expire_all()
    return {
        row.id: row
        for row in db.session.query(model).filter(link == definition.id)
    }


def _line(definition, periods):
    """``(place, date it answers, due date, its paycheck's payday)`` of each live row."""
    payday = {period.id: period.start_date for period in periods}
    return sorted(
        (row.place_in_line, row.occurs_on, row.due_date, payday[row.pay_period_id])
        for row in _rows(definition).values() if not row.is_deleted
    )


def _pay(client, row):
    """Mark *row* Paid by its own button."""
    door = "transfers/instance" if isinstance(row, Transfer) else "transactions"
    response = client.post(f"/{door}/{row.id}/mark-done")
    assert response.status_code == 200, response.data[:400]
    db.session.refresh(row)
    assert row.status.is_settled is True


def test_an_unpaid_month_whose_new_day_has_passed_keeps_its_day(
    seed_user, seed_periods, kind,
):
    """The 25th moved to the 10th on Feb 16: Feb 25 stays, and March is due Mar 10.

    finding#1565's case.  Every row that was there is still there, and May's 10th, inside
    the saved paychecks where its 25th was not, is the one row added.
    """
    definition = _monthly(seed_user, kind, _JAN_25)
    before = set(_rows(definition))

    _re_date(definition, _FEB_10, 2)
    assert _regenerate(definition, seed_user["scenario"].id) is None

    assert _line(definition, seed_periods) == [
        (1, _JAN_25, _JAN_25, date(2026, 1, 16)),
        (2, _FEB_25, _FEB_25, date(2026, 2, 13)),
        (3, _MAR_10, _MAR_10, date(2026, 2, 27)),
        (4, _APR_10, _APR_10, date(2026, 4, 10)),
        (5, _MAY_10, _MAY_10, date(2026, 5, 8)),
    ]
    assert before < set(_rows(definition))


def test_the_next_pass_moves_nothing(seed_user, seed_periods, kind):
    """A later save, with the same dates and on a later day, leaves every row where it is."""
    definition = _monthly(seed_user, kind, _JAN_25)
    _re_date(definition, _FEB_10, 2)
    _regenerate(definition, seed_user["scenario"].id)
    once = _line(definition, seed_periods)

    with _held_at(date(2026, 3, 12)):
        assert _regenerate(definition, seed_user["scenario"].id) is None

    assert _line(definition, seed_periods) == once


def test_a_paid_month_is_not_owed_again(
    auth_client, seed_user, seed_periods, kind,
):
    """Feb 10 paid, the day moved to the 25th: February owes nothing more, March its 25th.

    finding#5196's case.  May's 25th is past the saved paychecks, so its row goes and the
    next extension writes it.
    """
    definition = _monthly(seed_user, kind, _FEB_10)
    paid = _row_of(definition, _FEB_10)
    _pay(auth_client, paid)

    _re_date(definition, _FEB_25, 1)
    assert _regenerate(definition, seed_user["scenario"].id) is None

    assert _line(definition, seed_periods) == [
        (1, _FEB_10, _FEB_10, date(2026, 1, 30)),
        (2, _MAR_25, _MAR_25, date(2026, 3, 13)),
        (3, _APR_25, _APR_25, date(2026, 4, 24)),
    ]


def test_a_deleted_month_stays_deleted_and_comes_back_on_its_new_date(
    auth_client, seed_user, seed_periods, kind,
):
    """Mar 10 deleted, then the day moved to the 25th: nothing is owed in March.

    Brought back, it is the same bill, due the 25th.
    """
    definition = _monthly(seed_user, kind, _FEB_10)
    _delete(auth_client, _row_of(definition, _MAR_10))

    _re_date(definition, _FEB_25, 1)
    held = _regenerate(definition, seed_user["scenario"].id)

    assert held is None
    assert [entry[:2] for entry in _line(definition, seed_periods)] == [
        (1, _FEB_25), (3, _APR_25),
    ]
    assert months_deleted(definition) == [(2, None)]

    ctx = BalanceContext.build(definition.user_id)
    (march,) = months_to_bring_back(definition, ctx)
    assert march.placement.occurrence == _MAR_25
    bring_back(definition, march.id, ctx)
    db.session.commit()
    assert _regenerate(definition, seed_user["scenario"].id) is None
    assert _line(definition, seed_periods)[1] == (
        2, _MAR_25, _MAR_25, date(2026, 3, 13),
    )


def test_a_month_left_unpaid_in_an_ended_paycheck_moves_too(
    seed_user, seed_periods, kind,
):
    """Feb 10 unpaid in the paycheck that ended Feb 12, moved to the 25th: due Feb 25."""
    definition = _monthly(seed_user, kind, _FEB_10)
    left = _row_of(definition, _FEB_10)

    _re_date(definition, _FEB_25, 1)
    assert _regenerate(definition, seed_user["scenario"].id) is None

    assert _line(definition, seed_periods)[0] == (
        1, _FEB_25, _FEB_25, date(2026, 2, 13),
    )
    assert _row_of(definition, _FEB_25).id == left.id


def test_a_month_before_the_passes_own_reach_moves_too(
    seed_user, seed_periods, kind,
):
    """A new price from Mar 27 on, saved with the new day: March's row moves all the same.

    The pass reaches paychecks from the one holding the price's day; March's 10th, moving
    to the 25th, sits in one that ended before it.
    """
    definition = _monthly(seed_user, kind, _FEB_10)
    engine = transfer_recurrence if kind == "transfer" else recurrence_engine

    _re_date(definition, _FEB_25, 1)
    engine.regenerate_for_template(
        definition, _schedule(definition.user_id), seed_user["scenario"].id,
        effective_from=date(2026, 3, 27),
    )
    db.session.commit()

    assert [entry[:3] for entry in _line(definition, seed_periods)] == [
        (1, _FEB_25, _FEB_25), (2, _MAR_25, _MAR_25), (3, _APR_25, _APR_25),
    ]


def test_a_price_typed_by_hand_moves_with_its_month(
    auth_client, seed_user, seed_periods, kind,
):
    """March typed to $150.00, the day moved to the 25th: $150.00, due Mar 25, still held."""
    definition = _monthly(seed_user, kind, _FEB_10)
    typed = _row_of(definition, _MAR_10)
    _type_over(auth_client, typed, "150.00")

    _re_date(definition, _FEB_25, 1)
    held = _regenerate(definition, seed_user["scenario"].id)

    assert held.overridden == [typed.id]
    assert _line(definition, seed_periods)[1] == (
        2, _MAR_25, _MAR_25, date(2026, 3, 13),
    )
    row = _row_of(definition, _MAR_25)
    own = row.amount if kind == "transfer" else row.estimated_amount
    assert (row.id, own, row.is_override) == (typed.id, Decimal("150.00"), True)


def test_a_month_its_owner_moved_stays_where_they_put_it(
    auth_client, seed_user, seed_periods, kind,
):
    """March carried to Mar 27's paycheck by hand, the day moved to the 25th: it stays.

    It still answers March, so March is owed once.
    """
    definition = _monthly(seed_user, kind, _FEB_10)
    moved = _move(auth_client, _row_of(definition, _MAR_10), seed_periods[6])
    where = (moved.occurs_on, moved.due_date, moved.pay_period_id)

    _re_date(definition, _FEB_25, 1)
    held = _regenerate(definition, seed_user["scenario"].id)

    assert held.overridden == [moved.id]
    row = _rows(definition)[moved.id]
    assert (row.occurs_on, row.due_date, row.pay_period_id) == where
    assert [entry[0] for entry in _line(definition, seed_periods)] == [1, 2, 3]


def test_the_months_before_the_new_dates_start_keep_theirs(
    seed_user, seed_periods, kind,
):
    """On the 1st from Feb 1; from April, on the 20th: Feb 1 and Mar 1 stay as they are.

    Then the schedule is cut to one time.  An end that may stop the 3rd on, as one the app
    moved, leaves Mar 1, the second; its owner's own may stop any, and Mar 1 goes with the
    later ones (step#5218).  Taken away, each is planned again on the day it had.
    """
    definition = _monthly(seed_user, kind, _FEB_1)

    _re_date(definition, _APR_20, 3)
    assert _regenerate(definition, seed_user["scenario"].id) is None
    assert [entry[:2] for entry in _line(definition, seed_periods)] == [
        (1, _FEB_1), (2, _MAR_1), (3, _APR_20), (4, _MAY_20),
    ]

    for stops_from, left in ((3, [(1, _FEB_1), (2, _MAR_1)]), (1, [(1, _FEB_1)])):
        _re_date(
            definition, _APR_20, 3, end_bound=EndsAfterOccurrences(1),
            end_from_place=stops_from,
        )
        assert _regenerate(definition, seed_user["scenario"].id) is None
        assert [entry[:2] for entry in _line(definition, seed_periods)] == left

    _re_date(definition, _APR_20, 3, end_bound=NEVER_ENDS)
    assert _regenerate(definition, seed_user["scenario"].id) is None
    assert [entry[:2] for entry in _line(definition, seed_periods)] == [
        (1, _FEB_1), (2, _MAR_1), (3, _APR_20), (4, _MAY_20),
    ]


def test_a_preview_says_where_each_row_goes(
    auth_client, seed_user, seed_periods, kind,
):
    """What a refusal is told: March due Mar 25 in Mar 13's paycheck, April typed over too."""
    definition = _monthly(seed_user, kind, _FEB_10)
    march, april = _row_of(definition, _MAR_10), _row_of(definition, _APR_10)
    _type_over(auth_client, april, "150.00")
    engine = transfer_recurrence if kind == "transfer" else recurrence_engine

    _re_date(definition, _FEB_25, 1)
    preview = engine.preview_regeneration_for_template(
        definition, _schedule(definition.user_id), seed_user["scenario"].id,
        effective_from=_FEB_16,
    )

    assert {
        row_id: (left.due_date, left.pay_period_id)
        for row_id, left in preview.rewrites.items()
        if row_id in (march.id, april.id)
    } == {
        march.id: (_MAR_25, seed_periods[5].id),
        april.id: (_APR_25, seed_periods[8].id),
    }
    # The books questions read it there: an envelope counts on its paycheck's last day,
    # Mar 26 where March goes and Mar 12 where it is.
    calendar = calendar_for(definition.user_id)
    envelopes = EnvelopePaychecks(first=True)
    assert own_books_day(
        march, calendar, envelopes=envelopes, rewrite=preview.rewrites[march.id],
    ) == BooksDay(date(2026, 3, 26), True)
    assert own_books_day(
        march, calendar, envelopes=envelopes,
    ) == BooksDay(date(2026, 3, 12), True)
    assert [entry[:2] for entry in _line(definition, seed_periods)] == [
        (1, _FEB_10), (2, _MAR_10), (3, _APR_10), (4, _MAY_10),
    ]


@pytest.mark.parametrize("ends, held", [(None, True), (1, False)])
def test_use_the_template_leaves_an_earlier_months_row_held(
    auth_client, seed_user, seed_periods, ends, held,
):
    """Feb 25, the second, kept its day when the 10th began at March; the bill moved account.

    "Use the template" on Feb 25's row, held on the account it was on, leaves it there: the
    schedule names no Feb 25 now, and the row is still its February.  Cut to one time, the
    schedule has no February and the pass deletes the row, so there is no hold to leave.
    """
    bill = _bill(seed_user, seed_user["account"], _JAN_25)
    row = _row_of(bill, _FEB_25)
    assert row.pay_period_id == seed_periods[3].id
    _type_over(auth_client, row, "150.00")
    bill.newest_account_id = _savings(seed_user).id
    _re_date(bill, _MAR_10, 3, **(
        {} if ends is None else {"end_bound": EndsAfterOccurrences(ends)}
    ))

    answer = restored_by_use(
        [row], BalanceContext.build(bill.user_id), PassAhead(_FEB_16),
    )

    assert answer.handed_back == (row,)
    assert (row.id in answer.keep_their_hold) is held


def _paid_from_books_opened_on(seed_user, kind, opened_on, first):
    """A $100.00 *kind* every month from *first*, on an account opened *opened_on*.

    A bill sits on that account; a transfer leaves the owner's checking for it.
    """
    account = _account_opened_on(seed_user, "Opened later", opened_on)
    if kind == "transfer":
        return _standing(seed_user, account, first, price="100.00")
    return _bill(seed_user, account, first)


def test_a_new_day_the_books_hold_leaves_a_month_whose_new_day_has_passed(
    auth_client, seed_user, seed_periods, kind,
):
    """Books opened Feb 13, due the 18th, moved to the 13th on Feb 16: Feb 18 is still owed.

    The 13th is inside the opening and has passed, so February keeps its day, outside the
    books, and March is due Mar 13, where the new dates begin.  Ruling R-PC92 let this save
    drop February; ruling#5204, which owes each month once, replaces it.
    """
    definition = _paid_from_books_opened_on(seed_user, kind, _FEB_13, _FEB_18)
    february = _row_of(definition, _FEB_18)

    _edit(auth_client, definition, starts_on="2026-02-13")

    db.session.expire_all()
    assert definition.recurrence_rule.newest.starts_on == date(2026, 3, 13)
    assert _line(definition, seed_periods) == [
        (1, _FEB_18, _FEB_18, _FEB_13),
        (2, date(2026, 3, 13), date(2026, 3, 13), date(2026, 3, 13)),
        (3, date(2026, 4, 13), date(2026, 4, 13), _APR_10),
        (4, date(2026, 5, 13), date(2026, 5, 13), date(2026, 5, 8)),
    ]
    assert _row_of(definition, _FEB_18).id == february.id


def test_a_new_day_of_today_on_books_opened_today_is_refused(
    auth_client, seed_user, seed_periods, kind,
):
    """Books opened today, Feb 16, due the 18th, moved to the 16th: the save is refused.

    What the account held at the end of its opening day already has that day's payments in
    it, so February due today would count twice (ruling R-PC91).  Nothing is saved.  What it
    says is for a date nothing can be due on (a Decision on step#5216, task#6738); beside a
    change of how often, ``test_a_date_typed_on_the_opening_day``.
    """
    definition = _paid_from_books_opened_on(seed_user, kind, _FEB_16, _FEB_18)
    before = _line(definition, seed_periods)

    page = _edit(auth_client, definition, starts_on="2026-02-16").data.decode()

    assert "be due Feb 16, 2026. That day is already counted in an opening balance" in page
    db.session.expire_all()
    assert definition.recurrence_rule.newest.starts_on == _FEB_18
    assert _line(definition, seed_periods) == before


def test_a_paycheck_added_moves_none_onto_a_day_the_books_hold(
    seed_user, seed_periods, kind,
):
    """Due the 18th, its new date the 16th, the day the books open: filling Feb 13's leaves it.

    A row that waited for a paycheck moves when it is added (step#5216's task#6408).  Adding
    one asks its owner nothing and can refuse nothing, so February's keeps its day outside
    the opening balance, where moved there it would never leave the account.
    """
    definition = _paid_from_books_opened_on(seed_user, kind, _FEB_16, _FEB_18)
    before = _line(definition, seed_periods)
    _re_date(definition, _FEB_16, 1)

    populate_periods_from_active_templates(
        BalanceContext.build(seed_user["user"].id),
        [period.id for period in seed_periods if period.start_date == _FEB_13],
    )
    db.session.commit()

    assert before[0] == (1, _FEB_18, _FEB_18, _FEB_13)
    assert _line(definition, seed_periods) == before
