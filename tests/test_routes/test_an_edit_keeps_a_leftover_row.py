"""
Shekel Budget App -- an edit keeps an unpaid row left over from a paycheck that has ended

Plan step **credit_card:CC-6**, its task#4809, part 1 (finding#3036,
**ruling#4960**: "editing a bill only removes unpaid ones from paychecks it can still fill,
never one left over from a paycheck that has ended").

**The failing control.**  A save's regeneration reads the rule from today on, and read "not
in a paycheck from today on" as "the rule dropped this date": a bill whose own paycheck had
ended, sitting unpaid in a later one, was hard-deleted by the next save of its definition,
and checking read $1,000.00 where the bill still owed leaves $900.00.

**The money unless a case says otherwise.**  Paydays are Jan 2, Jan 16, Jan 30, Feb 13 and
Feb 27; checking opens at $1,000.00 and one $100.00 bill is unpaid, so it reads $900.00 at
the end of the bill's paycheck.  Today is Feb 14, Jan 30's paycheck over.  Every save posts
what its form renders.
"""

from datetime import date
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from app import ref_cache
from app.enums import PeriodPlacementEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import recurrence_engine, transfer_recurrence
from app.services.balance_at import BalanceContext, balance_at
from tests._test_helpers import (
    create_account_of_type,
    state_template_price,
    leftover_answer_for,
)
from tests.test_routes._statement_forms import form_fields
from tests.test_routes.test_card_repeating_row_moved import (
    _bill,
    _move,
    _reads,
    _row_of,
    _save,
    _schedule,
    _standing,
)
from tests.test_routes.test_card_row_with_no_date import _held_at
from tests.test_routes.test_definition_edit_strands_no_row import _account_opened_on

_JAN_1 = date(2026, 1, 1)
_JAN_10 = date(2026, 1, 10)
_JAN_30 = date(2026, 1, 30)
_FEB_5 = date(2026, 2, 5)
_FEB_10 = date(2026, 2, 10)
_FEB_14 = date(2026, 2, 14)
_FEB_26 = date(2026, 2, 26)
_MAR_10 = date(2026, 3, 10)


@pytest.fixture(name="on_feb_14")
def _on_feb_14():
    """Today is Feb 14, inside Feb 13's paycheck and after Jan 30's."""
    with _held_at(_FEB_14):
        yield


@pytest.fixture(name="on_jan_10")
def _on_jan_10():
    """Today is Jan 10, inside the owner's first paycheck."""
    with _held_at(_JAN_10):
        yield


def _url(template):
    """The door *template*'s edit form posts to."""
    kind = "transfers" if isinstance(template, TransferTemplate) else "templates"
    return f"/{kind}/{template.id}"


def _edit(client, template, **typed):
    """POST *template*'s edit form as a browser would, *typed* over what it renders."""
    url = _url(template)
    page = client.get(f"{url}/edit").data.decode()
    payload = [pair for pair in form_fields(page, url) if pair[0] not in typed]
    payload.extend(typed.items())
    return client.post(url, data=MultiDict(payload), follow_redirects=True)


def _saved(client, template, **typed):
    """Save the edit, and answer the Recurring page it lands on."""
    response = _edit(client, template, **typed)
    assert response.status_code == 200
    page = response.data.decode()
    assert "cannot be saved" not in page, page[page.find("cannot be saved") - 60:][:400]
    assert "conflict_apply" not in page, "the save stopped on the chooser"
    db.session.expire_all()
    return page


def _followed(client, template, row, **typed):
    """Save the edit, then answer "Follow the template" for *row* on the page it stops on."""
    url = _url(template)
    first = _edit(client, template, **typed)
    answer = f"conflict_decision_{row.id}"
    asked = form_fields(first.data.decode(), url)
    assert answer in dict(asked), "the chooser did not ask about the row"
    payload = [pair for pair in asked if pair[0] != answer]
    payload.append((answer, "use"))
    response = client.post(url, data=MultiDict(payload))
    assert response.status_code == 302
    db.session.expire_all()


def _put_and_followed(client, bill, paycheck, **typed):
    """Put Jan 30's row of *bill* in *paycheck*, typed over, then follow the template.

    The $130.00 typed is what the save asks about (step#5216, task#6440): a row only moved
    is not asked, and stays held where its owner put it.
    """
    row = _move(client, _row_of(bill, _JAN_30), paycheck)
    assert _save(client, row, estimated_amount="130.00").status_code == 200
    _followed(client, bill, row, **typed)
    return row


def _funded_from(template, placement):
    """Fund *template* from *placement* and write its rows again, as though made that way."""
    is_transfer = isinstance(template, TransferTemplate)
    template.recurrence_rule.newest.placement_id = ref_cache.period_placement_id(placement)
    db.session.flush()
    if is_transfer:
        db.session.query(Transfer).filter_by(transfer_template_id=template.id).delete()
    else:
        db.session.query(Transaction).filter_by(template_id=template.id).delete()
    engine = transfer_recurrence if is_transfer else recurrence_engine
    engine.generate_for_template(
        template, _schedule(template.user_id),
        BalanceContext.build(template.user_id).scenario_id,
    )
    db.session.commit()


def _placement(placement):
    """The "Funded from" choice as the form posts it."""
    return str(ref_cache.period_placement_id(placement))


def _live_dates(template):
    """Every live row's occurrence, in order."""
    if isinstance(template, TransferTemplate):
        query = db.session.query(Transfer.occurs_on).filter_by(
            transfer_template_id=template.id, is_deleted=False,
        )
    else:
        query = db.session.query(Transaction.occurs_on).filter_by(
            template_id=template.id, is_deleted=False,
        )
    return sorted(day for (day,) in query)


def _checking(seed_user, day, as_of=_FEB_14):
    """Checking's balance at the end of *day*, read on *as_of*."""
    return balance_at(
        seed_user["account"],
        BalanceContext.build(seed_user["user"].id, as_of=as_of), day,
    )


_ON_OR_AFTER = PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER
_CONTAINING = PeriodPlacementEnum.CONTAINING_DATE


@pytest.mark.usefixtures("on_feb_14")
class TestTheLeftoverRowStays:
    """The row stays in the paycheck it sits in, at its own price, dated from its own."""

    def test_its_funding_changed_with_nothing_asked(
        self, auth_client, seed_user, seed_periods,
    ):
        """Due Feb 5, funded by Feb 13's paycheck; the edit funds it from the one covering Feb 5.

        Its own paycheck, Jan 30's, ended Feb 12.  Nobody changed the row by hand, so no
        page asks about it: before, the one save deleted it and checking on Feb 26 read
        $1,000.00.
        """
        bill = _bill(seed_user, seed_user["account"], _FEB_5)
        _funded_from(bill, _ON_OR_AFTER)
        row_id = _row_of(bill, _FEB_5).id
        assert _checking(seed_user, _FEB_26) == Decimal("900.00")

        _saved(auth_client, bill, recurrence_placement=_placement(_CONTAINING))

        row = _row_of(bill, _FEB_5)
        assert row.id == row_id
        # Funded by its own paycheck now, so it is dated the 5th and not Feb 13's payday.
        assert (row.due_date, row.pay_period_id) == (_FEB_5, seed_periods[3].id)
        assert _checking(seed_user, _FEB_26) == Decimal("900.00")

    def test_followed_then_renamed(self, auth_client, seed_user, seed_periods):
        """finding#3036: moved and typed over, followed, then the bill is renamed.

        The rename names no date, and it was the save that deleted the row.  It takes the
        new name, as every row of the bill does.
        """
        bill = _bill(seed_user, seed_user["account"], _JAN_30)
        row = _put_and_followed(auth_client, bill, seed_periods[3], amount="120.00")

        _saved(auth_client, bill, name="Renamed")

        kept = _row_of(bill, _JAN_30)
        assert (kept.id, kept.name, kept.pay_period_id) == (
            row.id, "Renamed", seed_periods[3].id,
        )

    def test_the_dates_moved_too(self, auth_client, seed_user, seed_periods):
        """ruling#4960's example: $100.00 due Jan 30, the bill goes to $120.00 on the 10th.

        The rule no longer names Jan 30 at all.  The row stays at $100.00, the price on its
        own due date, beside Mar 10 at $120.00, and a later rename leaves it too.
        """
        bill = _bill(seed_user, seed_user["account"], _JAN_30)
        # Priced from Jan 1, so that Jan 30 reads the old price and not the edit's.
        state_template_price(bill, Decimal("100.00"), effective_on=_JAN_1)
        db.session.commit()
        row = _put_and_followed(
            auth_client, bill, seed_periods[3], amount="120.00", starts_on="2026-02-10",
        )

        _saved(auth_client, bill, name="Renamed")

        kept = _row_of(bill, _JAN_30)
        assert (kept.id, kept.due_date) == (row.id, _JAN_30)
        assert _reads(kept, _FEB_14) == Decimal("100.00")
        assert _reads(_row_of(bill, _MAR_10), _FEB_14) == Decimal("120.00")
        # $1,000.00 less the one $100.00 bill; Mar 10's is the next paycheck's.
        assert _checking(seed_user, _FEB_26) == Decimal("900.00")

    def test_a_transfers_row_stays_too(self, auth_client, seed_user, seed_periods):
        """The same pass serves a transfer: $200.00 to savings, so checking keeps $800.00."""
        savings = create_account_of_type(
            seed_user, db.session, "Savings", "Savings",
            anchor_balance=Decimal("0.00"), observed_on=date(2026, 1, 2),
        )
        transfer = _standing(seed_user, savings, _FEB_5)
        _funded_from(transfer, _ON_OR_AFTER)
        row_id = _row_of(transfer, _FEB_5).id

        _saved(auth_client, transfer, recurrence_placement=_placement(_CONTAINING))

        row = _row_of(transfer, _FEB_5)
        assert (row.id, row.due_date, row.pay_period_id) == (
            row_id, _FEB_5, seed_periods[3].id,
        )
        assert _checking(seed_user, _FEB_26) == Decimal("800.00")


class TestADateNoPaycheckHolds:
    """Before the first payday no paycheck holds the date, and none ever will."""

    @pytest.mark.usefixtures("on_jan_10")
    def test_its_row_stays_in_the_paycheck_that_funds_it(
        self, auth_client, seed_user, seed_periods,
    ):
        """Jan 1's bill, funded by Jan 2's paycheck; the edit funds it from Jan 1's own.

        Checking's books opened long before, so nothing refuses the save, and no later pass
        could write the row again: before, the save deleted it and checking on Jan 15 read
        $1,000.00.
        """
        bill = _bill(seed_user, seed_user["account"], _JAN_1)
        _funded_from(bill, _ON_OR_AFTER)
        row_id = _row_of(bill, _JAN_1).id

        _saved(auth_client, bill, recurrence_placement=_placement(_CONTAINING))

        row = _row_of(bill, _JAN_1)
        assert (row.id, row.due_date, row.pay_period_id) == (
            row_id, _JAN_1, seed_periods[0].id,
        )
        assert _checking(seed_user, date(2026, 1, 15), _JAN_10) == Decimal("900.00")


class TestWhatAnEditStillDeletes:
    """A row the pass could write again goes, as before."""

    @pytest.mark.usefixtures("on_feb_14", "seed_periods")
    def test_a_row_ahead_whose_date_the_edit_dropped(self, auth_client, seed_user):
        """The other direction: Mar 5's paycheck has not ended, so moving the bill drops it."""
        bill = _bill(seed_user, seed_user["account"], date(2026, 3, 5))

        _saved(auth_client, bill, starts_on="2026-03-10")

        assert _live_dates(bill) == [_MAR_10, date(2026, 4, 10), date(2026, 5, 10)]

    @pytest.mark.usefixtures("on_feb_14", "seed_periods")
    def test_a_date_past_the_saved_schedule(self, auth_client, seed_user):
        """May 10 funded from the next paycheck: the schedule ends before that payday.

        Its row goes, and the paycheck that funds it writes it when the schedule reaches
        it.  Kept, the row would hold its date in the wrong paycheck for good.
        """
        bill = _bill(seed_user, seed_user["account"], _MAR_10)
        assert _live_dates(bill)[-1] == date(2026, 5, 10)

        _saved(auth_client, bill, recurrence_placement=_placement(_ON_OR_AFTER))

        assert _live_dates(bill) == [_MAR_10, date(2026, 4, 10)]

    @pytest.mark.usefixtures("on_feb_14")
    def test_a_transfer_that_no_longer_repeats(
        self, auth_client, seed_user, seed_periods,
    ):
        """Feb 13's paycheck funded the row and is open, so "Does not repeat" clears it all."""
        savings = create_account_of_type(
            seed_user, db.session, "Savings", "Savings",
            anchor_balance=Decimal("0.00"), observed_on=date(2026, 1, 2),
        )
        transfer = _standing(seed_user, savings, _FEB_5)
        _funded_from(transfer, _ON_OR_AFTER)
        assert _row_of(transfer, _FEB_5).pay_period_id == seed_periods[3].id

        _saved(auth_client, transfer, recurrence_unit="")

        assert not _live_dates(transfer)


@pytest.mark.usefixtures("on_feb_14")
class TestTheBooksStillBoundIt:
    """A kept row goes to no account whose opening balance already holds its day."""

    def test_moved_to_later_books_with_its_dates_the_save_is_refused(
        self, auth_client, seed_user, seed_periods,
    ):
        """Savings opened Feb 10 and the row is due Jan 30: counted there, it counts twice.

        The edit moves the dates as well, so the rule names Jan 30 nowhere and only where
        the row would SIT can refuse it.
        """
        bill = _bill(seed_user, seed_user["account"], _JAN_30)
        row = _put_and_followed(auth_client, bill, seed_periods[3], amount="120.00")
        later = _account_opened_on(seed_user, "Later", _FEB_10)

        page = _edit(
            auth_client, bill, account_id=str(later.id), starts_on="2026-03-10",
        ).data.decode()

        assert "This change cannot be saved" in page
        assert "still projected and due 2026-01-30, and Later&#39;s books open 2026-02-10" in page
        db.session.expire_all()
        kept = _row_of(bill, _JAN_30)
        assert (kept.id, kept.account_id) == (row.id, seed_user["account"].id)
        assert bill.newest_account_id == seed_user["account"].id
        # It would sit inside the books; no pass would delete it, so nothing says one would.
        assert "would sit inside it.  Mark it paid or cancel it first" in page

    @pytest.mark.usefixtures("seed_periods")
    def test_one_its_archive_hid_is_asked_about_too(self, auth_client, seed_user):
        """The bill archived with Jan 30's unpaid, then moved to books opened Feb 10.

        Un-archiving would bring Jan 30's back on the account the save gives it, inside its
        opening balance (**ruling#528**), so the save is refused and the bill is as it was.
        """
        bill = _bill(seed_user, seed_user["account"], _JAN_30)
        row_id = _row_of(bill, _JAN_30).id
        assert auth_client.post(f"{_url(bill)}/archive").status_code == 302
        later = _account_opened_on(seed_user, "Later", _FEB_10)

        page = _edit(auth_client, bill, account_id=str(later.id)).data.decode()

        assert "This change cannot be saved" in page
        assert "is archived and still holds an unpaid item due 2026-01-30" in page
        db.session.expire_all()
        assert bill.newest_account_id == seed_user["account"].id
        hidden = db.session.get(Transaction, row_id)
        assert (hidden.is_deleted, hidden.account_id) == (True, seed_user["account"].id)

    @pytest.mark.usefixtures("seed_periods")
    def test_its_new_date_is_the_one_the_books_are_asked_about(
        self, auth_client, seed_user,
    ):
        """Stored due Feb 13 and left due Feb 5 by the save, against books opened Feb 10.

        The save funds the bill from the paycheck covering its date, so it re-dates the row
        onto a day the new account's opening holds.  The query that finds such rows reads
        the date STORED, which is after the opening.
        """
        bill = _bill(seed_user, seed_user["account"], _FEB_5)
        _funded_from(bill, _ON_OR_AFTER)
        later = _account_opened_on(seed_user, "Later", _FEB_10)

        page = _edit(
            auth_client, bill, account_id=str(later.id),
            recurrence_placement=_placement(_CONTAINING),
        ).data.decode()

        assert "This change cannot be saved" in page
        assert "due 2026-02-05, and Later&#39;s books open 2026-02-10" in page
        db.session.expire_all()
        row = _row_of(bill, _FEB_5)
        assert (row.due_date, row.account_id) == (
            date(2026, 2, 13), seed_user["account"].id,
        )

    @pytest.mark.usefixtures("seed_periods")
    def test_a_bill_before_the_next_due_date_typed_goes_with_its_bill(
        self, auth_client, seed_user,
    ):
        """The same edit, and Mar 10 typed as the next due date as well.

        ruling#5860: a date typed for March leaves February's unpaid bill where it is.  Feb
        13's paycheck funds it, due that day, which is after the new account's books opened
        on Feb 10, so it goes to that account and the save goes through.
        """
        bill = _bill(seed_user, seed_user["account"], _FEB_5)
        _funded_from(bill, _ON_OR_AFTER)
        later = _account_opened_on(seed_user, "Later", _FEB_10)

        _saved(
            auth_client, bill, account_id=str(later.id), starts_on="2026-03-10",
            recurrence_placement=_placement(_CONTAINING),
        )

        assert _live_dates(bill) == [
            _FEB_5, _MAR_10, date(2026, 4, 10), date(2026, 5, 10),
        ]
        kept = _row_of(bill, _FEB_5)
        assert (kept.due_date, kept.account_id) == (date(2026, 2, 13), later.id)
        assert _row_of(bill, _MAR_10).account_id == later.id

    def test_an_envelope_the_books_do_not_hold_goes_with_its_bill(
        self, auth_client, seed_user, seed_periods,
    ):
        """An envelope counts on its paycheck's last day, Feb 26, after books opened Feb 14.

        Its schedule would fund Feb 5 from Jan 30's paycheck, whose last day those books
        hold, so the rule drops the date.  That refused the save while the drop deleted the
        row.  The row stays now, outside the books, so there is nothing to refuse.
        """
        envelope = _bill(seed_user, seed_user["account"], _FEB_5)
        envelope.leftover_answer_id = leftover_answer_for(is_envelope=True)
        _funded_from(envelope, _ON_OR_AFTER)
        row_id = _row_of(envelope, _FEB_5).id
        later = _account_opened_on(seed_user, "Later", _FEB_14)

        _saved(
            auth_client, envelope, account_id=str(later.id),
            recurrence_placement=_placement(_CONTAINING),
        )

        row = _row_of(envelope, _FEB_5)
        assert (row.id, row.account_id, row.pay_period_id) == (
            row_id, later.id, seed_periods[3].id,
        )
