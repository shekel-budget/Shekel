"""The loan setup door refuses a start its account's records cannot hold.

Card step#2436, ruling#3954 and ruling#4040, task#4090.  Setting up a
loan's terms moves its account's books start to the loan's origination, and a
loan's original amount is what it owed at the end of that day, so money that
moved by then is already inside it.  Payments can be recorded before a loan is
set up, so the setup door asks first and refuses with a sentence; the database
refuses the same state when the terms are inserted, at COMMIT, with none.

**Nor may the start strand a still-projected recurring row** (ruling R-PC88,
task#4206, the card's adversarial review's M1).  An origination later
than the account's opening record moves its books start later, past any such
row on or before it, which the walk would then drop and a maintain pass
retire without a word.  The database holds no planned-row rule, so the door's
refusal is the only one.

Every case here is an Auto Loan account whose opening record is Jan 2, 2026,
set up as originating Feb 27, 2026 unless a case says otherwise: the record
holds every day below, so only the origination can bound them.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from markupsafe import escape

from app.exceptions import ValidationError
from app.extensions import db
from app.models.loan_anchor_event import LoanAnchorEvent
from app.models.loan_features import RateHistory
from app.models.loan_params import LoanParams
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import planned_rows_books, transfer_recurrence
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import (
    BooksStart,
    BooksStartKind,
    books_start,
    earliest_recorded_movement_day,
)
from app.services.generation_schedule import GenerationSchedule
from app.services.recurrence import RecurrenceResolutionError

from tests._recurring_items import monthly_transfer
from tests._test_helpers import (
    create_account_via_service,
    create_settled_transfer,
    installment_day,
    make_cadence_rule,
    match_a_line,
    state_template_price,
)
from tests.oracles.recurrence_baseline import EVERY_PERIOD

#: The day every account here opens its record on, and the origination every
#: setup here submits unless a case says otherwise.
_RECORD_OPENS = date(2026, 1, 2)
_ORIGINATION = date(2026, 2, 27)

#: The recurring payment into the account, as the planned-row refusal names it.
_PAYMENT = "Car payment"


def _setup_form(
    stated_on: date, origination: date = _ORIGINATION,
) -> dict[str, str]:
    """Return a $30,000 Auto Loan setup from *origination*, owing $25,000 on *stated_on*."""
    return {
        "original_principal": "30000.00",
        "anchor_balance": "25000.00",
        "anchor_date": stated_on.isoformat(),
        "interest_rate": "5.000",
        "term_months": "60",
        "origination_date": origination.isoformat(),
        "payment_day": "15",
    }


def _unconfigured_loan(seed_user, name):
    """Return a committed Auto Loan account, not yet set up, whose record opens Jan 2.

    Through the factory alone (``create_account_via_service``): its one
    opening record is the books this door moves, so a second one opened
    earlier would grade nothing this file names.
    """
    account = create_account_via_service(
        seed_user, db.session, "Auto Loan", name,
        anchor_balance=Decimal("0"), observed_on=_RECORD_OPENS,
    )
    db.session.commit()
    return account


def _paid_before_setup(seed_user, period, paid_on, name):
    """Return an unset-up loan account $500 was paid into on *paid_on*, settled and committed.

    The payment is a transfer from the owner's checking account, the shape
    a loan payment recorded before the loan's terms has.
    """
    account = _unconfigured_loan(seed_user, name)
    create_settled_transfer(
        seed_user, seed_user["account"], account, period,
        amount=Decimal("500.00"), settled_on=paid_on,
    )
    db.session.commit()
    return account


def _assert_nothing_written(account):
    """Assert the refused setup left no params, origination rate or stated balance."""
    assert db.session.query(LoanParams).filter_by(
        account_id=account.id,
    ).count() == 0, "a refused setup left LoanParams behind"
    assert db.session.query(RateHistory).filter_by(
        account_id=account.id,
    ).count() == 0, "a refused setup left the origination rate behind"
    assert db.session.query(LoanAnchorEvent).filter_by(
        account_id=account.id,
    ).count() == 0, "a refused setup left the stated balance behind"


def _paying_every_paycheck(seed_user, seed_periods, account, starts_on):
    """Return the Projected rows a $500 every-paycheck transfer into *account* generated.

    From the owner's checking account, from *starts_on*, over the ten seeded
    paychecks (paid every other Friday from Jan 2, 2026), committed.  The walk
    drops an occurrence on or before the account's books start, its Jan 2
    record, so a rule starting Jan 2 first lands on Jan 16.  Generated raw, as
    the R-PC88 restatement tests generate theirs
    (``tests/test_services/test_opening_restatement_planned_rows.py``), since
    the state is a definition's rows standing before the loan is set up.
    """
    template = TransferTemplate(
        user_id=seed_user["user"].id,
        newest_from_account_id=seed_user["account"].id,
        newest_to_account_id=account.id,
        name=_PAYMENT,
    )
    db.session.add(template)
    db.session.flush()
    state_template_price(template, Decimal("500.00"))
    make_cadence_rule(template, EVERY_PERIOD, starts_on=starts_on)
    db.session.refresh(template)
    rows = transfer_recurrence.generate_for_template(
        template,
        GenerationSchedule.for_period_ids(
            BalanceContext.build(seed_user["user"].id),
            {period.id for period in seed_periods},
        ),
        seed_user["scenario"].id,
    )
    db.session.commit()
    assert rows, "the fixture must generate rows for the start to strand"
    return rows


def _rows_into(account):
    """Return every transfer into *account* as the database holds it: id, day, status, deletion."""
    db.session.expire_all()
    return db.session.query(
        Transfer.id, Transfer.due_date, Transfer.status_id, Transfer.is_deleted,
    ).filter_by(to_account_id=account.id).order_by(Transfer.id).all()


def _planned_row_refusal(origination: date, due: date) -> bytes:
    """Return, as the page renders it, the refusal naming the live row due *due*.

    ``StrandedRow.described()`` and ``consequence()`` for a live bill-dated
    row its schedule drops; the remedy is the loan's own: cancel it, or an
    origination before its day (``mark it paid`` would record money moving
    before the loan's start, which the records bound refuses in turn).
    """
    return escape(
        f"This loan cannot start on {origination.isoformat()}: the recurring "
        f'"{_PAYMENT}" is still projected and due {due.isoformat()}.  An '
        "opening is the balance at the END of its day, so that unpaid item "
        "would sit inside it and stop being planned.  Cancel it first, or "
        f"enter an origination date before {due.isoformat()}."
    ).encode()


class TestALoansStartIsRefusedOnItsRecords:
    """``create_params`` asks ``cash_ledger.reject_loan_start_on_or_after_records``."""

    @pytest.mark.parametrize(("paid_on", "period_index"), [
        (date(2026, 2, 19), 3),  # before the origination
        (date(2026, 2, 27), 4),  # ON the origination day (ruling#4040)
    ])
    def test_a_start_on_or_after_a_payment_is_refused_whole(
        self, auth_client, seed_user, seed_periods, paid_on, period_index,
    ):
        """$500 moved into the account on or before Feb 27, so a loan starting Feb 27 is refused.

        The stated day does not matter, and both are tried: Mar 1, after the
        payment, would also meet the tracking-start refusal (ruling R-R115),
        and Feb 27, the origination itself, states nothing beyond the loan's
        original amount, which is what that refusal's own remedy offers.
        Neither can make the loan hold a payment it started after, so the
        start's sentence is the one the owner reads, and the tracking start's
        is not.  Nothing is written: the refusal is asked before the params
        are added.
        """
        account = _paid_before_setup(
            seed_user, seed_periods[period_index], paid_on,
            "Paid Before It Started",
        )
        refusal = escape(
            "This loan cannot start on 2026-02-27: this account already "
            f"records money moving on {paid_on.isoformat()}, and a loan's "
            "original amount is what it owed at the end of its first day -- "
            "so that money would be counted twice.  Enter an origination date "
            f"before {paid_on.isoformat()}, or re-date the movement first."
        ).encode()

        for stated_on in (date(2026, 3, 1), _ORIGINATION):
            resp = auth_client.post(
                f"/accounts/{account.id}/loan/setup",
                data=_setup_form(stated_on),
            )
            assert resp.status_code == 200, stated_on
            assert refusal in resp.data, stated_on
            assert b"A payment into this loan already moved money" not in resp.data
            _assert_nothing_written(account)

    def test_a_start_the_day_before_a_payment_is_accepted(
        self, auth_client, seed_user, seed_periods,
    ):
        """$500 moved Feb 28, the day after the origination: the loan sets up and starts Feb 27.

        The refusal's other side, one day out.  The payment stays where it
        was recorded, and the account's books now start on the loan's
        origination owing its original amount
        (``cash_ledger.books_start``), not on its Jan 2 record.
        The origination-day sentence case of
        ``test_setup_states_the_balance.py`` submits the same setup for what
        the tracking start records; this one grades the start.
        """
        paid_on = date(2026, 2, 28)
        account = _paid_before_setup(
            seed_user, seed_periods[4], paid_on, "Paid After It Started",
        )

        resp = auth_client.post(
            f"/accounts/{account.id}/loan/setup",
            data=_setup_form(_ORIGINATION),
        )
        assert resp.status_code == 302
        assert db.session.query(LoanParams).filter_by(
            account_id=account.id,
        ).count() == 1
        assert earliest_recorded_movement_day(account.id) == paid_on
        assert books_start(account.id) == BooksStart(
            opened_on=_ORIGINATION,
            figure=Decimal("30000.00"),
            kind=BooksStartKind.LOAN_TERMS,
        )

    @pytest.mark.usefixtures("seed_periods")
    def test_a_start_on_or_after_a_matched_line_is_refused_whole(self, auth_client, seed_user):
        """A bank line matched on Feb 19 bounds the start as a payment would.

        FIRING CONTROL for the second bound: nobody gave the matched money a
        bank day, so the movement bound returns without counting anything.
        The match is built raw (``match_a_line``) because no
        door builds one on an amortizing account: the reconcile pages refuse
        a loan.  The database counts the state anyway, so the door has to
        refuse it first.  ``seed_periods`` (by mark) gives the owner the
        calendar a setup past the refusal runs on, so with the refusal
        deleted this case reaches the database's own refusal at COMMIT
        (measured), not some earlier error.
        """
        early = date(2026, 2, 19)
        account = _unconfigured_loan(seed_user, "Matched Before It Started")
        match_a_line(seed_user, account, early)
        assert earliest_recorded_movement_day(account.id) is None, (
            "this case isolates the MATCHED-LINE bound; a movement would make "
            "the bound before it answer first"
        )

        resp = auth_client.post(
            f"/accounts/{account.id}/loan/setup",
            data=_setup_form(_ORIGINATION),
        )
        assert resp.status_code == 200
        assert escape(
            "This loan cannot start on 2026-02-27: you have matched a bank "
            "line your bank posted on 2026-02-19 in this account, and a "
            "loan's original amount is what it owed at the end of its first "
            "day -- so that money would be counted twice, once in the loan's "
            "amount and once in the row that explains the line.  Enter an "
            "origination date before 2026-02-19, or undo that match first."
        ).encode() in resp.data
        _assert_nothing_written(account)


class TestALoansStartIsRefusedOverItsProjectedRows:
    """``create_params`` asks ``opening_service.reject_loan_start_stranding_planned_rows``.

    Ruling R-PC88 at the setup door.  The account records no movement and no
    match, so the records bound above has nothing to refuse and the
    planned-row rule is the one graded.
    """

    def test_a_start_past_projected_rows_is_refused_whole(
        self, auth_client, seed_user, seed_periods,
    ):
        """Four $500 rows stand on Jan 16 to Feb 27, so a loan starting Feb 27 is refused.

        The adversarial review's reproduction: before this refusal, the setup
        answered 302 and moved the books start from Jan 2 to Feb 27 past all
        four.  FIRING CONTROL for the new ask: with it deleted from
        ``_setup_refusal``, this case is set up (measured).  The refusal names
        the EARLIEST stranded row, whose day an origination must precede to
        hold every one.  Nothing is written, the books start where the record
        says, and every row stands as it was.
        """
        account = _unconfigured_loan(seed_user, "Planned Before It Started")
        rows = _paying_every_paycheck(
            seed_user, seed_periods, account, seed_periods[0].start_date,
        )
        first_due = min(row.due_date for row in rows)
        assert first_due == date(2026, 1, 16), (
            "precondition: the walk drops Jan 2, the record's own day"
        )
        assert earliest_recorded_movement_day(account.id) is None, (
            "this case isolates the PLANNED-ROW bound"
        )
        before = _rows_into(account)

        resp = auth_client.post(
            f"/accounts/{account.id}/loan/setup",
            data=_setup_form(_ORIGINATION),
        )

        assert resp.status_code == 200
        assert _planned_row_refusal(_ORIGINATION, first_due) in resp.data
        _assert_nothing_written(account)
        assert books_start(account.id) == BooksStart(
            opened_on=_RECORD_OPENS, figure=Decimal("0.00"),
            kind=BooksStartKind.LOAN_NOT_SET_UP,
        )
        assert _rows_into(account) == before

    def test_a_start_on_a_projected_rows_day_is_refused(
        self, auth_client, seed_user, seed_periods,
    ):
        """A rule starting Feb 27 puts its first row on Feb 27, the day the loan would start.

        A loan's original amount is what it owed at the END of its first
        day (ruling#4040), so a row due on it sits inside the start,
        the strict comparison every books bound shares
        (``books_boundary.books_hold``).
        """
        account = _unconfigured_loan(seed_user, "Planned On Its Start")
        rows = _paying_every_paycheck(
            seed_user, seed_periods, account, seed_periods[4].start_date,
        )
        assert min(row.due_date for row in rows) == _ORIGINATION

        resp = auth_client.post(
            f"/accounts/{account.id}/loan/setup",
            data=_setup_form(_ORIGINATION),
        )

        assert resp.status_code == 200
        assert _planned_row_refusal(_ORIGINATION, _ORIGINATION) in resp.data
        _assert_nothing_written(account)

    def test_a_start_the_day_before_its_first_projected_row_is_accepted(
        self, auth_client, seed_user, seed_periods,
    ):
        """The same rule, the loan starting Feb 26: every row is after the start, so it sets up.

        The refusal's other side, one day out.  The books now start on the
        loan's origination owing its original amount, and the Feb 27 row is
        inside them.
        """
        day_before = _ORIGINATION - timedelta(days=1)
        account = _unconfigured_loan(seed_user, "Planned After Its Start")
        _paying_every_paycheck(
            seed_user, seed_periods, account, seed_periods[4].start_date,
        )

        resp = auth_client.post(
            f"/accounts/{account.id}/loan/setup",
            data=_setup_form(day_before, origination=day_before),
        )

        assert resp.status_code == 302
        assert db.session.query(LoanParams).filter_by(
            account_id=account.id,
        ).count() == 1
        assert books_start(account.id) == BooksStart(
            opened_on=day_before, figure=Decimal("30000.00"),
            kind=BooksStartKind.LOAN_TERMS,
        )

    @pytest.mark.usefixtures("seed_periods")
    @pytest.mark.parametrize("before, starts, held", [
        (True, date(2026, 1, 16), date(2026, 1, 16)),
        (False, date(2026, 1, 19), date(2026, 1, 18)),
        (False, date(2026, 1, 26), date(2026, 1, 18)),
    ])
    def test_a_payment_a_closed_bank_moves_is_asked_both_its_days(
        self, auth_client, seed_user, before, starts, held,
    ):
        """Planned for Sunday, Jan 18: taken on Friday the 16th, or on Tuesday the 20th.

        Taken before, a loan starting on the 16th began owing what was left after it.  Taken
        after, one starting on the 19th has no installment due the 18th (step#1253's
        Decision), and one starting on the 26th must come before the earlier of the two,
        not only before the 20th.  *held* is the day the refusal names; the start it says to
        enter is taken, and the payment stands.
        """
        account = _unconfigured_loan(seed_user, "Taken On Another Day")
        paying = monthly_transfer(
            seed_user, account, date(2026, 1, 18), before=before,
        )
        planned = _rows_into(account)
        assert planned[0].due_date == date(2026, 1, 18)

        def _set_up(on):
            return auth_client.post(
                f"/accounts/{account.id}/loan/setup",
                data={**_setup_form(on, origination=on), "payment_day": "18"},
            )

        refused = _set_up(starts)
        says = " (its money moves 2026-01-16)" if before else ""

        assert escape(
            f"This loan cannot start on {starts}: the recurring "
            f'"{paying.name}" is still projected and due 2026-01-18{says}.  An '
        ).encode() in refused.data
        assert f"or enter an origination date before {held}.".encode() in refused.data
        _assert_nothing_written(account)

        assert _set_up(held - timedelta(days=1)).status_code == 302
        assert _rows_into(account) == planned

    def test_a_schedule_no_walk_can_read_refuses_the_setup(
        self, auth_client, seed_user, seed_periods, monkeypatch, caplog,
    ):
        """Fail closed: with no walk there is no telling whether the start strands a row.

        Ruling R-PC97's answer, the restatement door's
        (``test_opening_restatement_planned_rows``), in the loan's words.  The
        start is Feb 26, which the readable schedule ACCEPTS (the case above),
        so the refusal is the unread schedule's and nothing else's.
        """
        day_before = _ORIGINATION - timedelta(days=1)
        account = _unconfigured_loan(seed_user, "Unreadable Before It Started")
        _paying_every_paycheck(
            seed_user, seed_periods, account, seed_periods[4].start_date,
        )

        def refusing(*_args, **_kwargs):
            raise RecurrenceResolutionError("a rule no door writes")

        monkeypatch.setattr(planned_rows_books, "resolved_with_books", refusing)

        resp = auth_client.post(
            f"/accounts/{account.id}/loan/setup",
            data=_setup_form(day_before, origination=day_before),
        )

        assert resp.status_code == 200
        assert escape(
            f"This loan cannot start on {day_before.isoformat()} while a "
            "recurring item moving money in this account has a schedule that "
            "cannot be read: repair its schedule first."
        ).encode() in resp.data
        _assert_nothing_written(account)
        assert f"Refusing to set up account {account.id}'s loan" in caplog.text


class TestTheSetupIsTheRemedyAMovementRefusalNames:
    """The setup door is where the movement refusal sends a loan not set up.

    task#4207: before it, that refusal named the opening restatement,
    which refuses every amortizing account, so its remedy was unreachable.
    """

    def test_a_payment_refused_before_setup_lands_once_the_loan_starts_before_it(
        self, auth_client, seed_user, seed_periods,
    ):
        """$500 paid Jan 2, the record's own day, is refused; set up as starting Dec 31, it lands.

        The sentence's own claim, graded: set up the loan with the day it
        started, and its books then start on that day.  The first settle is
        refused and rolled back, so the setup asks its records bound over an
        account that records nothing; the same settle then commits, and the
        books start on the loan's origination owing its original amount.
        """
        account = _unconfigured_loan(seed_user, "Paid On Its Record")
        with pytest.raises(ValidationError, match=r"Paid On Its Record is not set up yet"):
            create_settled_transfer(
                seed_user, seed_user["account"], account,
                seed_periods[0], amount=Decimal("500.00"),
                settled_on=_RECORD_OPENS,
            )
        db.session.rollback()
        assert earliest_recorded_movement_day(account.id) is None

        started = date(2025, 12, 31)
        resp = auth_client.post(
            f"/accounts/{account.id}/loan/setup",
            data=_setup_form(started, origination=started),
        )
        assert resp.status_code == 302
        assert books_start(account.id) == BooksStart(
            opened_on=started, figure=Decimal("30000.00"),
            kind=BooksStartKind.LOAN_TERMS,
        )

        create_settled_transfer(
            seed_user, seed_user["account"], account,
            seed_periods[0], amount=Decimal("500.00"),
            settled_on=_RECORD_OPENS,
            due_date=installment_day(account, seed_periods[0]),
        )
        db.session.commit()
        assert earliest_recorded_movement_day(account.id) == _RECORD_OPENS
