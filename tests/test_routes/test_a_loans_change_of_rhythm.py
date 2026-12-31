"""
Shekel Budget App -- a loan's own payment starts a changed rhythm after what is paid for

Step#5216, its task#6206 (its Decision).  A bill made to repeat at another rhythm ends its
old line and starts after the stretch its last paid one covers (**ruling#5684**).  The loan
sets its own payment's dates, so nobody names one there: the save starts it on the first of
the loan's installments from the day the next stretch begins.

**The failing control** is d49fbec6c, where that start was written after the save, by the
sync: March was paid for twice, a monthly payment started at a place already paid, an
archived payment came back on both schedules, and the new amount went into the old
schedule's prices.  A case that passed there too says so.

Paydays are every 14 days from Jan 2 to May 8, 2026, whose paycheck ends May 21; today is
Mar 20.  Every write goes through the door its owner uses, and each case reads the edit
page's list first: what it says is what the save does.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import PeriodPlacementEnum, RecurrenceUnitEnum
from app.extensions import db
from app.models.transfer_template import TransferTemplate
from app.services import transfer_recurrence
from app.services.pay_calendar import calendar_for
from app.services.recurrence import (
    EndsAfterOccurrences,
    EndsOnDate,
    reauthor_rule,
    recurrence_spec,
)
from tests._definition_edits import delete_by_its_popover, post_edit, save_edit
from tests._held_clock import held_at
from tests._recurring_items import (
    empty_savings,
    monthly_transfer,
    price_read_at,
    row_answering,
    schedule_of,
)
from tests._test_helpers import (
    make_cadence_rule,
    make_loan_payment_template,
    state_template_price,
)
from tests.oracles.recurrence_baseline import EVERY_PERIOD
from tests.test_routes._coming_dates_list import listed_by
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_a_loans_start_keeps_each_place import (
    _beside_the_payment,
    _loan,
    _press,
)
from tests.test_routes.test_an_edit_keeps_a_leftover_row import _live_dates
from tests.test_routes.test_what_a_loans_start_leaves_alone import (
    _set_payment_day,
    _stored,
)

_JAN_1 = date(2026, 1, 1)
_FEB_1 = date(2026, 2, 1)
_FEB_15 = date(2026, 2, 15)
_MAR_1 = date(2026, 3, 1)
_MAR_13 = date(2026, 3, 13)
_MAR_15 = date(2026, 3, 15)
_MAR_20 = date(2026, 3, 20)
_MAR_27 = date(2026, 3, 27)
_APR_1 = date(2026, 4, 1)
_APR_10 = date(2026, 4, 10)
_APR_15 = date(2026, 4, 15)
_APR_24 = date(2026, 4, 24)
_MAY_1 = date(2026, 5, 1)
_MAY_8 = date(2026, 5, 8)

#: The paydays before today.
_PAYDAYS_GONE = [
    date(2026, 1, 2), date(2026, 1, 16), date(2026, 1, 30), date(2026, 2, 13),
    date(2026, 2, 27), _MAR_13,
]

#: Originated Dec 10, due the 1st: its first installment is New Year's Day, which the bank takes
#: on Jan 2, the first payday (step#1253).  So January's payment is place 1 and still owed
#: wherever it is not paid, February's is place 2 and March's is place 3.
_DEC_10 = date(2025, 12, 10)

#: Three years old, due the 18th: its first installment is Mar 18 2023.
_FEB_14_2023 = date(2023, 2, 14)


@pytest.fixture(name="on_mar_20", autouse=True)
def _on_mar_20():
    """Today is Mar 20, inside Mar 13's paycheck, before anyone signs in."""
    with held_at(_MAR_20):
        yield


def _repeats(unit):
    """The Repeat box's answer for every one *unit*."""
    return {"recurrence_unit": str(ref_cache.recurrence_unit_id(unit))}


_EVERY_PAYCHECK = RecurrenceUnitEnum.PERIOD
_EVERY_MONTH = RecurrenceUnitEnum.MONTH


def _own(seed_user, loan, **kwargs):
    """The loan's own payment as its page sets it up, its rows generated."""
    own = make_loan_payment_template(db.session, seed_user, loan, **kwargs)
    transfer_recurrence.generate_for_template(
        own, schedule_of(own.user_id), seed_user["scenario"].id,
    )
    db.session.commit()
    return own


def _pay_each(client, definition, days):
    """Mark the payment due on each of *days* paid."""
    for day in days:
        _pay(client, row_answering(definition, day))


def _changed(client, definition, **typed):
    """Save the edit, the page's list read first and held to what the save leaves.

    The list is a few lines long and can run past the saved paychecks, so the two are
    compared as far as both go.

    Returns:
        Each of the list's lines from today on, as ``(due now, due once saved)``.
    """
    listing = listed_by(client, definition, **typed)
    assert (listing.refusal, listing.dots) == (None, [])
    save_edit(client, definition, **typed)
    to_pay = [day for day in _live_dates(definition) if day >= _MAR_20]
    listed = [line.due_after for line in listing.dates if line.due_after >= _MAR_20]
    if definition.is_active:
        both = min(len(to_pay), len(listed))
        assert both > 1 and listed[:both] == to_pay[:both]
    return [
        (line.due_now, line.due_after) for line in listing.dates if line.due_after >= _MAR_20
    ]


def _refused(client, definition, **typed):
    """Save the edit, assert it changed nothing, and answer the page it lands on."""
    before = (
        _stored(definition), definition.recurrence_rule.newest.unit_id, _live_dates(definition),
    )
    page = post_edit(client, definition, **typed).data.decode()
    db.session.expire_all()
    assert before == (
        _stored(definition), definition.recurrence_rule.newest.unit_id, _live_dates(definition),
    )
    return page


def _ends(definition, bound):
    """Give *definition* the end its owner set before it was the loan's payment."""
    rule = definition.recurrence_rule
    reauthor_rule(
        rule, replace(recurrence_spec(rule), end_bound=bound),
        calendar_for(definition.user_id),
    )
    db.session.commit()


@pytest.mark.usefixtures("seed_periods")
class TestWhereItStarts:
    """After the stretch its latest paid or due one covers, at the place after it."""

    def test_monthly_made_every_paycheck(self, auth_client, seed_user):
        """March is paid, so nothing is owed on Mar 27: it starts on April's first payday."""
        own = _own(seed_user, _loan(seed_user, _DEC_10))
        _pay_each(auth_client, own, [_FEB_1, _MAR_1])

        lines = _changed(auth_client, own, **_repeats(_EVERY_PAYCHECK))

        # The list said nothing was due where April's was, so the page never said it goes.
        assert lines[:2] == [(_APR_1, _APR_10), (None, _APR_24)]
        assert _stored(own) == (_APR_10, 4)
        assert _live_dates(own) == [_JAN_1, _FEB_1, _MAR_1, _APR_10, _APR_24, _MAY_8]

    def test_every_paycheck_made_monthly(self, auth_client, seed_user):
        """Six paid through Mar 13: Mar 27 stays due as March's second, and April is next.

        Read by the sync it started at place 4, Feb 13's paid one, so April, May and June
        were planned by nothing.
        """
        own = _own(seed_user, _loan(seed_user, _DEC_10), cadence=EVERY_PERIOD)
        _pay_each(auth_client, own, _PAYDAYS_GONE)

        lines = _changed(auth_client, own, **_repeats(_EVERY_MONTH))

        assert lines[:3] == [(_MAR_27, _MAR_27), (_APR_10, _APR_1), (None, _MAY_1)]
        assert _stored(own) == (_APR_1, 8)
        assert _live_dates(own) == [*_PAYDAYS_GONE, _MAR_27, _APR_1, _MAY_1]

    def test_one_still_due_covers_its_month(self, auth_client, seed_user):
        """Due the 25th, February paid: Mar 25 is still due and pays March."""
        own = _own(seed_user, _loan(seed_user, _DEC_10, 25))
        _pay_each(auth_client, own, [date(2026, 1, 25), date(2026, 2, 25)])

        _changed(auth_client, own, **_repeats(_EVERY_PAYCHECK))

        assert own.recurrence_rule.newest.starts_on == _APR_10
        assert _live_dates(own) == [
            date(2026, 1, 25), date(2026, 2, 25), date(2026, 3, 25),
            _APR_10, _APR_24, _MAY_8,
        ]

    def test_one_that_has_not_begun(self, auth_client, seed_user):
        """First installment Apr 1, nothing paid: Mar 27 is the paycheck it falls in.

        It passed before too: the loan's next installment is all there is to start on.
        """
        own = _own(seed_user, _loan(seed_user, date(2026, 3, 25)))
        assert _live_dates(own) == [_APR_1, _MAY_1]

        lines = _changed(auth_client, own, **_repeats(_EVERY_PAYCHECK))

        assert lines[:2] == [(_APR_1, _MAR_27), (None, _APR_10)]
        assert _stored(own) == (_MAR_27, 1)
        assert _live_dates(own) == [_MAR_27, _APR_10, _APR_24, _MAY_8]

    def test_a_loan_years_older_than_its_first_paycheck(self, auth_client, seed_user):
        """From Mar 18 2023 March 2026 is place 37, so the new dates start at 38, not 1.

        Its 2023 to 2025 places have no payments and never did.  January, February and
        March stay owed.
        """
        own = _own(seed_user, _loan(seed_user, _FEB_14_2023, 18))
        overdue = [date(2026, month, 18) for month in (1, 2, 3)]

        _changed(auth_client, own, **_repeats(_EVERY_PAYCHECK))

        assert _stored(own) == (_APR_10, 38)
        assert _live_dates(own) == [*overdue, _APR_10, _APR_24, _MAY_8]

    def test_nothing_of_it_is_left_before_today(self, auth_client, seed_user):
        """The same with its three overdue ones deleted: still place 38, and a rename holds it.

        No row keeps a place before April, and a start at place 1 would read as a payment
        that has not begun, which the next save moves to Mar 27.
        """
        own = _own(seed_user, _loan(seed_user, _FEB_14_2023, 18))
        for month in (1, 2, 3):
            delete_by_its_popover(auth_client, row_answering(own, date(2026, month, 18)))

        _changed(auth_client, own, **_repeats(_EVERY_PAYCHECK))
        save_edit(auth_client, own, name="House payment")

        assert _stored(own) == (_APR_10, 38)
        assert _live_dates(own) == [_APR_10, _APR_24, _MAY_8]


@pytest.mark.usefixtures("seed_periods")
def test_a_first_installment_deleted_before_stays_deleted(auth_client, seed_user):
    """A second transfer into a loan is stopped with Apr 1 deleted, then becomes its payment.

    The loan's own is archived first, and its first installment is Apr 1.  The loan dates its
    payment, so nobody typed Apr 1 and the deleted one is not owed again (step#5216's Decision
    for its task#6408).  "Starts on" typed for a transfer no loan dates is due that day
    (``test_the_list_and_its_save_agree.py::test_a_schedule_given_again``).
    """
    own, second = _beside_the_payment(
        seed_user, _loan(seed_user, date(2026, 3, 10)), _APR_1,
    )
    delete_by_its_popover(auth_client, row_answering(second, _APR_1))
    save_edit(auth_client, second, recurrence_unit="")
    assert second.recurrence_rule is None
    _press(auth_client, own, "archive")

    save_edit(
        auth_client, second, starts_on="2026-04-01", recurrence_end_mode="never",
        recurrence_placement=str(
            ref_cache.period_placement_id(PeriodPlacementEnum.CONTAINING_DATE),
        ),
        interval_n="1", **_repeats(_EVERY_MONTH),
    )

    assert _stored(second) == (_APR_1, 1)
    assert _live_dates(second) == [date(2026, 5, 1)]


@pytest.mark.usefixtures("seed_periods")
class TestALaterSaveLeavesIt:
    """Apr 10 is later than the next payday, and nothing pulls it back to Mar 27."""

    @pytest.fixture(name="own")
    def _changed_already(self, auth_client, seed_user):
        """The loan's own payment, March paid, made every paycheck."""
        own = _own(seed_user, _loan(seed_user, _DEC_10))
        _pay_each(auth_client, own, [_FEB_1, _MAR_1])
        _changed(auth_client, own, **_repeats(_EVERY_PAYCHECK))
        return own

    def _holds(self, own):
        """Whether it is where the change of rhythm left it."""
        return (_stored(own), _live_dates(own)) == (
            (_APR_10, 4), [_JAN_1, _FEB_1, _MAR_1, _APR_10, _APR_24, _MAY_8],
        )

    def test_renamed(self, auth_client, own):
        """A new name moves no date."""
        page = save_edit(auth_client, own, name="House payment")

        assert "House payment" in page
        assert self._holds(own)

    def test_archived_and_brought_back(self, auth_client, own):
        """It comes back on the dates it had."""
        _press(auth_client, own, "archive")
        _press(auth_client, own, "unarchive")

        assert self._holds(own)

    def test_the_loans_due_day_moves(self, auth_client, own):
        """Due the 5th: every paycheck still pays it, from the same payday."""
        _set_payment_day(auth_client, db.session.merge(own).newest_to_account, 5)

        assert self._holds(own)

    def test_made_monthly_the_due_day_then_moves_it(self, auth_client, seed_user):
        """Every paycheck made monthly, then due the 15th: Apr 15 and May 15, no other."""
        loan = _loan(seed_user, _DEC_10)
        paid = _own(seed_user, loan, cadence=EVERY_PERIOD)
        _pay_each(auth_client, paid, _PAYDAYS_GONE)
        _changed(auth_client, paid, **_repeats(_EVERY_MONTH))

        _set_payment_day(auth_client, loan, 15)

        assert _stored(paid) == (_APR_15, 8)
        assert _live_dates(paid) == [
            *_PAYDAYS_GONE, _MAR_27, _APR_15, date(2026, 5, 15),
        ]

    @pytest.mark.parametrize("day", [26, 28])
    def test_the_due_day_moves_beside_an_old_payment_still_due(
        self, auth_client, seed_user, day,
    ):
        """Mar 27 is still due from every paycheck: it stays, and the monthly ones move.

        Due the 26th or the 28th, March has an installment left, and seven paychecks' payments
        pay March.  Mar 27's was moved onto that installment, and took the start (task#6405).
        """
        loan = _loan(seed_user, _DEC_10)
        paid = _own(seed_user, loan, cadence=EVERY_PERIOD)
        _pay_each(auth_client, paid, _PAYDAYS_GONE)
        _changed(auth_client, paid, **_repeats(_EVERY_MONTH))

        _set_payment_day(auth_client, loan, day)

        assert _stored(paid) == (date(2026, 4, day), 8)
        assert _live_dates(paid) == [*_PAYDAYS_GONE, _MAR_27, date(2026, 4, day)]

    def test_every_other_paycheck_moved_by_half_its_step(self, auth_client, seed_user):
        """From Apr 24, then due the 20th: installments on Apr 10 and May 8, and it pays both.

        Apr 24 is 14 days from each.  The later one would leave April unpaid.
        """
        loan = _loan(seed_user, _DEC_10)
        own = _own(seed_user, loan)
        _pay_each(auth_client, own, [_FEB_1, _MAR_1])
        save_edit(auth_client, own, interval_n="2", **_repeats(_EVERY_PAYCHECK))
        assert _stored(own) == (_APR_24, 4)

        _set_payment_day(auth_client, loan, 20)

        assert _stored(own) == (_APR_10, 4)
        assert _live_dates(own) == [_JAN_1, _FEB_1, _MAR_1, _APR_10, _MAY_8]


@pytest.mark.usefixtures("seed_periods")
class TestItWasArchived:
    """The repeat changed while it was archived: it comes back on the new dates alone."""

    def test_it_comes_back_on_one_schedule(self, auth_client, seed_user):
        """Mar 13, Mar 27, Apr 1 and May 1 came back beside the new dates before."""
        own = _own(seed_user, _loan(seed_user, _DEC_10))
        _pay_each(auth_client, own, [_FEB_1, _MAR_1])
        _press(auth_client, own, "archive")

        save_edit(auth_client, own, **_repeats(_EVERY_PAYCHECK))

        assert _stored(own) == (_APR_10, 4)
        assert _live_dates(own) == [_FEB_1, _MAR_1]

        _press(auth_client, own, "unarchive")

        assert _stored(own) == (_APR_10, 4)
        assert _live_dates(own) == [_JAN_1, _FEB_1, _MAR_1, _APR_10, _APR_24, _MAY_8]


@pytest.mark.usefixtures("seed_periods")
class TestItsAmount:
    """An amount typed with the new repeat is the new schedule's (**ruling#4960**)."""

    def test_the_payment_still_due_keeps_its_price(self, auth_client, seed_user):
        """$1,200.00 a month made $600.00 a paycheck, January and March still owed.

        Jan 1 and Mar 1 are $1,200.00 each and each payday from Apr 10 is $600.00.  Through
        May 8: 1,200 + 1,200 + 600 + 600 + 600 = $4,200.00.
        """
        own = _own(
            seed_user, _loan(seed_user, _DEC_10),
            derive_from_loan=False, amount="1200.00",
        )
        _pay_each(auth_client, own, [_FEB_1])

        _changed(auth_client, own, amount="600.00", **_repeats(_EVERY_PAYCHECK))

        assert _live_dates(own) == [_JAN_1, _FEB_1, _MAR_1, _APR_10, _APR_24, _MAY_8]
        assert [
            price_read_at(row_answering(own, day), _MAR_20)
            for day in (_JAN_1, _MAR_1, _APR_10, _APR_24, _MAY_8)
        ] == [Decimal("1200.00")] * 2 + [Decimal("600.00")] * 3


@pytest.mark.usefixtures("seed_periods")
class TestATransferMovedOntoTheLoan:
    """Nothing it paid was the loan's, so it starts on the loan's next installment."""

    def test_monthly_made_every_paycheck(self, auth_client, seed_user):
        """March went to savings, so the loan is owed from the next payday, as before."""
        extra = monthly_transfer(seed_user, empty_savings(seed_user), _FEB_1, price="100.00")
        loan = _loan(seed_user, date(2023, 12, 10))
        _pay_each(auth_client, extra, [_FEB_1, _MAR_1])

        _changed(
            auth_client, extra, to_account_id=str(loan.id), **_repeats(_EVERY_PAYCHECK),
        )

        assert _stored(extra) == (_MAR_27, 3)
        assert _live_dates(extra) == [
            _FEB_1, _MAR_1, _MAR_27, _APR_10, _APR_24, _MAY_8,
        ]

    def test_every_paycheck_made_monthly(self, auth_client, seed_user):
        """Apr 1 takes Mar 27's place, and none is left to pay on Mar 27."""
        extra = TransferTemplate(
            user_id=seed_user["user"].id, name="To savings",
            newest_from_account_id=seed_user["account"].id,
            newest_to_account_id=empty_savings(seed_user).id,
        )
        db.session.add(extra)
        db.session.flush()
        state_template_price(extra, Decimal("100.00"))
        make_cadence_rule(extra, EVERY_PERIOD, starts_on=_PAYDAYS_GONE[0])
        db.session.flush()
        transfer_recurrence.generate_for_template(
            extra, schedule_of(extra.user_id), seed_user["scenario"].id,
        )
        db.session.commit()
        loan = _loan(seed_user, date(2023, 12, 10))
        _pay_each(auth_client, extra, _PAYDAYS_GONE)

        lines = _changed(
            auth_client, extra, to_account_id=str(loan.id), **_repeats(_EVERY_MONTH),
        )

        assert lines[:2] == [(_MAR_27, _APR_1), (None, _MAY_1)]
        assert _stored(extra) == (_APR_1, 7)
        assert _live_dates(extra) == [*_PAYDAYS_GONE, _APR_1, _MAY_1]


@pytest.mark.usefixtures("seed_periods")
class TestASecondTransferBecomesThePayment:
    """One whose owner put its next date ahead keeps the payments its owner left it."""

    @pytest.fixture(name="own")
    def _the_loans_own(self, seed_user):
        """The payment that is archived, of a loan due the 1st."""
        own = make_loan_payment_template(
            db.session, seed_user, _loan(seed_user, _DEC_10),
        )
        db.session.commit()
        return own

    @pytest.fixture(name="extra")
    def _paid_twice(self, auth_client, seed_user, own):
        """$100.00 into the loan on the 15th, February and March paid."""
        extra = monthly_transfer(seed_user, own.newest_to_account, _FEB_15, price="100.00")
        _pay_each(auth_client, extra, [_FEB_15, _MAR_15])
        return extra

    def test_on_one_of_the_loans_own_dates(self, auth_client, own, extra):
        """Apr 15 kept and May 1 typed: a start on Apr 1 would be a payment added."""
        save_edit(auth_client, extra, starts_on=_MAY_1.isoformat())
        dates = [_FEB_15, _MAR_15, _APR_15, _MAY_1]
        assert (_stored(extra), _live_dates(extra)) == ((_MAY_1, 4), dates)

        _press(auth_client, own, "archive")

        assert (_stored(extra), _live_dates(extra)) == ((_MAY_1, 4), dates)

    def test_april_was_skipped(self, auth_client, own, extra):
        """April's was made May 15's: it becomes May 1's, and April stays skipped."""
        save_edit(auth_client, extra, starts_on="2026-05-15", next_due_taken_by="3")
        assert _stored(extra) == (date(2026, 5, 15), 3)

        _press(auth_client, own, "archive")

        assert _stored(extra) == (_MAY_1, 3)
        assert _live_dates(extra) == [_FEB_15, _MAR_15, _MAY_1]

    def test_may_was_skipped(self, auth_client, own, extra):
        """Apr 15 kept and May's made Jun 15's: June's moves, and May stays skipped.

        Two months lie between Apr 15 and the start, so April's is not where the loan's
        dates begin: from there May would be owed after all.
        """
        save_edit(auth_client, extra, starts_on="2026-06-15", next_due_taken_by="4")
        assert _stored(extra) == (date(2026, 6, 15), 4)

        _press(auth_client, own, "archive")

        assert _stored(extra) == (date(2026, 6, 1), 4)
        assert _live_dates(extra) == [_FEB_15, _MAR_15, _APR_15]

    def test_its_first_payment_is_ahead_of_the_loans_next(
        self, auth_client, seed_user, own,
    ):
        """Its first is May 1's and nothing before it pays the loan, so it pays Apr 1's.

        It passed before too: a line's first place is the loan's next installment's.
        """
        extra = monthly_transfer(seed_user, own.newest_to_account, _MAY_1, price="100.00")
        assert _stored(extra) == (_MAY_1, 1)

        _press(auth_client, own, "archive")

        assert _stored(extra) == (_APR_1, 1)
        assert _live_dates(extra) == [_APR_1, _MAY_1]


@pytest.mark.usefixtures("seed_periods")
class TestRefused:
    """The page's list and the save refuse in the same words, and nothing is written."""

    @pytest.mark.parametrize("bound, words", [
        (
            EndsOnDate(on=date(2026, 4, 5)),
            "This stops repeating on Apr 5, 2026, before the new schedule&#39;s first "
            "date, Apr 10, 2026. Archive it, or set it up again with no end date.",
        ),
        (
            EndsAfterOccurrences(count=3),
            "This repeats 3 times, and none are left to be due on Apr 10, 2026. "
            "Archive it, or set it up again with no end.",
        ),
    ])
    def test_its_own_end_is_before_the_new_schedule(
        self, auth_client, seed_user, bound, words,
    ):
        """Its "Ends" box is locked, so the words name what its owner can do."""
        own = _own(seed_user, _loan(seed_user, _DEC_10))
        _pay_each(auth_client, own, [_FEB_1, _MAR_1])
        _ends(own, bound)

        listing = listed_by(auth_client, own, **_repeats(_EVERY_PAYCHECK))
        page = _refused(auth_client, own, **_repeats(_EVERY_PAYCHECK))

        assert words in page
        assert listing.refusal == words.replace("&#39;", "'")

    def test_a_date_posted_with_the_new_repeat(self, auth_client, seed_user):
        """The loan sets the date, so a crafted one is still refused, as it was before."""
        own = _own(seed_user, _loan(seed_user, _DEC_10))

        page = _refused(
            auth_client, own, starts_on=_APR_24.isoformat(), **_repeats(_EVERY_PAYCHECK),
        )

        assert (
            "A loan payment runs from the loan&#39;s first installment until it is paid off, "
            "so when it starts and stops is not something you set."
        ) in page
