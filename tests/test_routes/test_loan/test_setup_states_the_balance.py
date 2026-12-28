"""Loan route tests: the balance and its day the owner states when a loan is set up.

Moved out of ``test_setup.py`` as they were (step#7324), once it passed 1,000 lines.
"""

from datetime import date
from html.parser import HTMLParser
from decimal import Decimal

import pytest

from app import ref_cache
from app.extensions import db
from app.models.loan_params import LoanParams
from app.models.loan_features import RateHistory
from app.models.ref import AccountType
from app.services import account_service

from tests._empty import EMPTY_LIST
from tests._ledger_reads import posted_loan_balance_at
from tests._test_helpers import create_settled_transfer


class TestLoanSetup:
    """The setup form's "balance today" and its "as of" day: taken, refused and shown again."""

    @pytest.mark.usefixtures("seed_periods")
    def test_setup_prefills_the_stated_balance_and_its_day(self, auth_client):
        """The setup form opens on the account's anchor balance, stated for today.

        Plan step R20: the "balance today" field prefills from the account's
        latest cash assertion (the $15,000 typed when the account was made)
        and its "as of" date from today, the setup date, bounded above by
        today -- what the form submits unchanged is the door's default.
        """
        loan_type = db.session.query(AccountType).filter_by(name="Auto Loan").one()
        resp = auth_client.post(
            "/accounts",
            data={
                "name": "Prepop Auto",
                "account_type_id": str(loan_type.id),
                "anchor_balance": "15000",
            },
            follow_redirects=True,
        )
        assert resp.status_code == 200
        assert b'name="current_principal"' not in resp.data
        # Read input by input (review 7f): a second input of a name ahead of
        # the real box is what a browser posts first and the server reads.
        values, _ = self._inputs(resp.data)
        assert values.get("anchor_balance") == ["15000.00"]
        assert values.get("anchor_date") == ["2026-03-20"]
        assert b'max="2026-03-20" value="2026-03-20"' in resp.data

    def _unconfigured_auto_loan(self, seed_user, name, opened_on=None):
        """Return a committed, not-yet-configured Auto Loan account.

        ``opened_on`` is the day its books open (its opening assertion's
        day, today when omitted): a test that records a payment into the
        account before setup passes an earlier one, since the ledger refuses
        a movement dated before the books open.
        """
        loan_type = db.session.query(AccountType).filter_by(name="Auto Loan").one()
        account = account_service.create_account(
            account_service.AccountSpec(
                user_id=seed_user["user"].id,
                account_type_id=loan_type.id,
                name=name,
                anchor_balance=Decimal("0"),
                observed_on=opened_on,
            ),
        )
        db.session.add(account)
        db.session.commit()
        return account

    def _stored_anchors(self, account):
        """Return ``[(date, balance, source id)]`` for every stored anchor row."""
        from app.models.loan_anchor_event import LoanAnchorEvent as _LAE  # pylint: disable=import-outside-toplevel
        rows = (
            db.session.query(_LAE)
            .filter(_LAE.account_id == account.id)
            .order_by(_LAE.id)
            .all()
        )
        return [(e.anchor_date, e.anchor_balance, e.source_id) for e in rows]

    @pytest.mark.usefixtures("seed_periods")
    def test_setup_records_the_stated_balance_as_a_tracking_start(self, auth_client, seed_user):
        """A loan originating before the stated day gets ONE tracking_start at that day.

        Plan step R20 (ruling R-R72 part 3, finding REC-519).  A $30,000
        loan originating 2025-01-01, set up on the frozen 2026-03-20 with
        "balance today" $25,000 as of 2026-02-15: the door appends exactly
        one ``tracking_start`` at (2026-02-15, $25,000) in the same
        transaction as the params, the genesis walk resets to it, and
        the dashboard reads $25,000 with the row labelled a tracking start.
        Until R20 the $25,000 landed in ``LoanParams.current_principal`` and
        the loan read as unpaid since 2025 (the R-R71 calendar).
        """
        account = self._unconfigured_auto_loan(seed_user, "Mid-life Setup")

        resp = auth_client.post(
            f"/accounts/{account.id}/loan/setup",
            data={
                "original_principal": "30000.00",
                "anchor_balance": "25000.00",
                "anchor_date": "2026-02-15",
                "interest_rate": "5.000",
                "term_months": "60",
                "origination_date": "2025-01-01",
                "payment_day": "15",
            },
        )
        assert resp.status_code == 302
        from app.enums import LoanAnchorSourceEnum  # pylint: disable=import-outside-toplevel
        assert self._stored_anchors(account) == [(
            date(2026, 2, 15), Decimal("25000.00"),
            ref_cache.loan_anchor_source_id(LoanAnchorSourceEnum.TRACKING_START),
        )]
        assert posted_loan_balance_at(
            account.id, seed_user["scenario"].id, date.today(),
        ) == Decimal("25000.00")
        page = auth_client.get(f"/accounts/{account.id}/loan")
        assert page.status_code == 200
        assert b"25,000.00" in page.data
        # The anchors card's row badge, not the tracking-start FORM's label
        # (which every configured loan's page renders).
        assert (
            b'<span class="badge bg-secondary ms-1">Tracking start</span>'
            in page.data
        )

    @pytest.mark.usefixtures("seed_periods")
    def test_setup_asserts_nothing_for_a_loan_originating_after_today(
        self, auth_client, seed_user,
    ):
        """A loan not yet originated is configured, and no assertion is written.

        The form still submits its prefilled pair (today, the account's
        anchor), but a loan originating 2026-06-01 has no balance today: the
        origination IS its assertion (plan step R20), and the stated pair --
        necessarily dated before origination -- is not a refusal either,
        since no date on or before today could satisfy the bound.
        """
        account = self._unconfigured_auto_loan(seed_user, "Future Setup")

        resp = auth_client.post(
            f"/accounts/{account.id}/loan/setup",
            data={
                "original_principal": "30000.00",
                "anchor_balance": "0.00",
                "anchor_date": "2026-03-20",
                "interest_rate": "5.000",
                "term_months": "60",
                "origination_date": "2026-06-01",
                "payment_day": "15",
            },
        )
        assert resp.status_code == 302
        assert db.session.query(LoanParams).filter_by(account_id=account.id).one()
        assert self._stored_anchors(account) == EMPTY_LIST

    @pytest.mark.usefixtures("seed_periods")
    def test_setup_refuses_a_stated_day_before_origination(self, auth_client, seed_user):
        """A stated day before an ORIGINATED loan's origination is refused whole.

        The origination half of the ``[origination_date, today]`` bound
        (plan step R20), refused the way the two dashboard doors refuse a
        pre-origination date: the form re-renders with the sentence, and
        neither params, rate row nor anchor row is written.
        """
        account = self._unconfigured_auto_loan(seed_user, "Refused Setup")

        resp = auth_client.post(
            f"/accounts/{account.id}/loan/setup",
            data={
                "original_principal": "30000.00",
                "anchor_balance": "25000.00",
                "anchor_date": "2024-12-31",
                "interest_rate": "5.000",
                "term_months": "60",
                "origination_date": "2025-01-01",
                "payment_day": "15",
            },
        )
        assert resp.status_code == 200
        assert (
            b"Balance date cannot be before the loan&#39;s origination date "
            b"(2025-01-01)." in resp.data
        )
        assert db.session.query(LoanParams).filter_by(
            account_id=account.id,
        ).count() == 0
        assert db.session.query(RateHistory).filter_by(
            account_id=account.id,
        ).count() == 0
        assert self._stored_anchors(account) == EMPTY_LIST

    @pytest.mark.usefixtures("seed_periods")
    def test_setup_refuses_a_stated_day_after_today(self, auth_client, seed_user):
        """The schema refuses a stated day in the future; nothing is written."""
        account = self._unconfigured_auto_loan(seed_user, "Future-dated Setup")

        resp = auth_client.post(
            f"/accounts/{account.id}/loan/setup",
            data={
                "original_principal": "30000.00",
                "anchor_balance": "25000.00",
                "anchor_date": "2026-03-21",
                "interest_rate": "5.000",
                "term_months": "60",
                "origination_date": "2025-01-01",
                "payment_day": "15",
            },
        )
        assert resp.status_code == 200
        assert b"Please correct the highlighted errors" in resp.data
        assert db.session.query(LoanParams).filter_by(
            account_id=account.id,
        ).count() == 0
        assert self._stored_anchors(account) == EMPTY_LIST

    @pytest.mark.usefixtures("seed_periods")
    def test_setup_requires_the_stated_pair(self, auth_client, seed_user):
        """A submission carrying only the retired ``current_principal`` field is refused.

        A stale client's field is dropped by the schema's EXCLUDE policy,
        which leaves the required pair missing -- so the door refuses rather
        than configuring a loan whose stated balance it silently lost.
        """
        account = self._unconfigured_auto_loan(seed_user, "Stale Client Setup")

        resp = auth_client.post(
            f"/accounts/{account.id}/loan/setup",
            data={
                "original_principal": "30000.00",
                "current_principal": "25000.00",
                "interest_rate": "5.000",
                "term_months": "60",
                "origination_date": "2025-01-01",
                "payment_day": "15",
            },
        )
        assert resp.status_code == 200
        assert b"Please correct the highlighted errors" in resp.data
        assert db.session.query(LoanParams).filter_by(
            account_id=account.id,
        ).count() == 0
        assert self._stored_anchors(account) == EMPTY_LIST

    @staticmethod
    def _setup_form(anchor_date, origination_date="2025-01-01"):
        """Return a $30,000 auto-loan setup form stating $25,000 as of *anchor_date*."""
        return {
            "original_principal": "30000.00",
            "anchor_balance": "25000.00",
            "anchor_date": anchor_date,
            "interest_rate": "5.000",
            "term_months": "60",
            "origination_date": origination_date,
            "payment_day": "15",
        }

    @pytest.mark.parametrize("stated_on", ["2026-02-27", "2026-03-01"])
    def test_setup_refuses_a_stated_day_on_or_after_a_payment_and_writes_nothing(
        self, auth_client, seed_user, seed_periods, stated_on,
    ):
        """Ruling R-R115 ("Same rule at setup"): the setup door refuses as the dashboard's does.

        A $500 payment into the account moves money on Feb 27, 2026 (seed
        period 4's first day), before its loan is set up.  A balance stated
        for that day or for Mar 1 would start the loan's record after a
        payment it holds, so the setup is refused WHOLE: the form re-renders
        asking for an earlier day, and neither params, rate row nor anchor row
        is written.
        """
        account = self._unconfigured_auto_loan(
            seed_user, "Paid Before Setup", opened_on=date(2026, 1, 2),
        )
        create_settled_transfer(
            seed_user, seed_user["account"], account,
            seed_periods[4], amount=Decimal("500.00"),
            settled_on=date(2026, 2, 27),
        )
        db.session.commit()

        resp = auth_client.post(
            f"/accounts/{account.id}/loan/setup",
            data=self._setup_form(stated_on),
        )
        assert resp.status_code == 200
        stated = date.fromisoformat(stated_on).strftime("%b %-d, %Y").encode()
        assert (
            b"A payment into this loan already moved money on Feb 27, 2026, "
            b"on or before " + stated in resp.data
        )
        assert (
            b"Enter the balance as of a date after Jan 1, 2025 and before "
            b"Feb 27, 2026." in resp.data
        )
        assert db.session.query(LoanParams).filter_by(
            account_id=account.id,
        ).count() == 0
        assert db.session.query(RateHistory).filter_by(
            account_id=account.id,
        ).count() == 0
        assert self._stored_anchors(account) == EMPTY_LIST

    def test_setup_records_a_stated_day_before_the_first_payment(
        self, auth_client, seed_user, seed_periods,
    ):
        """The day before the Feb 27 payment starts the record: one tracking start, Feb 26."""
        account = self._unconfigured_auto_loan(
            seed_user, "Stated Before Paying", opened_on=date(2026, 1, 2),
        )
        create_settled_transfer(
            seed_user, seed_user["account"], account,
            seed_periods[4], amount=Decimal("500.00"),
            settled_on=date(2026, 2, 27),
        )
        db.session.commit()

        resp = auth_client.post(
            f"/accounts/{account.id}/loan/setup",
            data=self._setup_form("2026-02-26"),
        )
        assert resp.status_code == 302
        from app.enums import LoanAnchorSourceEnum  # pylint: disable=import-outside-toplevel
        assert self._stored_anchors(account) == [(
            date(2026, 2, 26), Decimal("25000.00"),
            ref_cache.loan_anchor_source_id(LoanAnchorSourceEnum.TRACKING_START),
        )]

    def test_setup_does_not_count_a_zero_close(self, auth_client, seed_user, seed_periods):
        """Ruling R-BAL155 at setup: a $0.00 close moved no money and refuses nothing.

        The account's payment due Mar 15 (the loan's own day, so also the
        installment it would skip) is closed at $0.00 on Feb 27, before
        setup.  A balance stated for Mar 16 -- after the close's settle day,
        its due date and its installment alike -- is recorded as the tracking
        start it is, so no day of the close is counted.
        """
        account = self._unconfigured_auto_loan(
            seed_user, "Closed Empty Before Setup", opened_on=date(2026, 1, 2),
        )
        create_settled_transfer(
            seed_user, seed_user["account"], account,
            seed_periods[4], amount=Decimal("500.00"),
            settled_amount=Decimal("0.00"), settled_on=date(2026, 2, 27),
            due_date=date(2026, 3, 15),
        )
        db.session.commit()

        resp = auth_client.post(
            f"/accounts/{account.id}/loan/setup",
            data=self._setup_form("2026-03-16"),
        )
        assert resp.status_code == 302
        assert [
            (anchor_date, balance)
            for anchor_date, balance, _ in self._stored_anchors(account)
        ] == [(date(2026, 3, 16), Decimal("25000.00"))]

    def test_setup_asks_for_the_origination_day_when_no_later_day_comes_before_the_payment(
        self, auth_client, seed_user, seed_periods,
    ):
        """A payment the day after the origination leaves the origination day.

        $500 moves into the account on Feb 28, before its loan is set up with
        an origination of Feb 27 (the payment guard, ruling R-C, has no loan
        terms to compare against until then).  No day falls strictly between
        the origination and the payment, so every stated day that would
        record a tracking start is on or after the payment, and one before
        the origination is refused as pre-origination: the sentence asks for
        the origination day itself -- which states nothing beyond the original
        amount -- and names Record balance for the correction, rather than
        asking for "a date before" the payment, which would send the owner
        to the origination day without saying the stated balance is then
        dropped.  Following it configures the loan with no tracking start.
        A payment ON or before the origination is refused at setup instead
        (ruling#4040; ``test_a_loans_start_is_refused_on_its_records.py``):
        the loan's books open on its origination, so that money is already
        inside its opening.
        """
        paid_on, period_index = date(2026, 2, 28), 4
        account = self._unconfigured_auto_loan(
            seed_user, "Paid Around Its Origination", opened_on=date(2026, 1, 2),
        )
        create_settled_transfer(
            seed_user, seed_user["account"], account,
            seed_periods[period_index], amount=Decimal("500.00"),
            settled_on=paid_on,
        )
        db.session.commit()

        resp = auth_client.post(
            f"/accounts/{account.id}/loan/setup",
            data=self._setup_form("2026-03-01", origination_date="2026-02-27"),
        )
        assert resp.status_code == 200
        assert (
            b"No date after the loan&#39;s origination (Feb 27, 2026) comes "
            b"before that payment: enter Feb 27, 2026 as the date" in resp.data
        )
        assert b"Enter the balance as of a date after" not in resp.data
        assert db.session.query(LoanParams).filter_by(
            account_id=account.id,
        ).count() == 0

        resp = auth_client.post(
            f"/accounts/{account.id}/loan/setup",
            data=self._setup_form("2026-02-27", origination_date="2026-02-27"),
        )
        assert resp.status_code == 302
        assert db.session.query(LoanParams).filter_by(
            account_id=account.id,
        ).count() == 1
        assert self._stored_anchors(account) == EMPTY_LIST

    def test_setup_asks_for_a_day_between_the_origination_and_the_payment(
        self, auth_client, seed_user, seed_periods,
    ):
        """Two days after the origination, one day between them records, and it is asked for.

        The loan originates Feb 27 and $500 moved into the account on Mar 1,
        before setup; a balance stated for Mar 10 is refused.  Feb 28 is the
        one stated day that both follows the origination and precedes the
        payment, so the sentence names BOTH bounds -- the origination day
        satisfies "before Mar 1" alone and records nothing -- and following
        it records one tracking start on Feb 28.
        """
        account = self._unconfigured_auto_loan(
            seed_user, "Paid Two Days In", opened_on=date(2026, 1, 2),
        )
        create_settled_transfer(
            seed_user, seed_user["account"], account,
            seed_periods[4], amount=Decimal("500.00"),
            settled_on=date(2026, 3, 1),
        )
        db.session.commit()

        resp = auth_client.post(
            f"/accounts/{account.id}/loan/setup",
            data=self._setup_form("2026-03-10", origination_date="2026-02-27"),
        )
        assert resp.status_code == 200
        assert (
            b"Enter the balance as of a date after Feb 27, 2026 and before "
            b"Mar 1, 2026." in resp.data
        )
        assert b"No date after the loan" not in resp.data
        assert db.session.query(LoanParams).filter_by(
            account_id=account.id,
        ).count() == 0
        assert db.session.query(RateHistory).filter_by(
            account_id=account.id,
        ).count() == 0

        resp = auth_client.post(
            f"/accounts/{account.id}/loan/setup",
            data=self._setup_form("2026-02-28", origination_date="2026-02-27"),
        )
        assert resp.status_code == 302
        from app.enums import LoanAnchorSourceEnum  # pylint: disable=import-outside-toplevel
        assert self._stored_anchors(account) == [(
            date(2026, 2, 28), Decimal("25000.00"),
            ref_cache.loan_anchor_source_id(LoanAnchorSourceEnum.TRACKING_START),
        )]

    @staticmethod
    def _inputs(page):
        """Return ``({name: [values]}, {checked names})`` for every ``<input>`` on *page*.

        Each value is read off its OWN input, so a value that came back in
        the wrong box does not count as coming back; and EVERY input of a
        name is kept, in page order, because a browser posts them all and
        the server reads the FIRST (review 7e: keeping only the last let a
        hidden duplicate ahead of the real box pass).
        """
        class _Inputs(HTMLParser):
            """Collect every input's name, value and checked flag."""

            def __init__(self):
                super().__init__()
                self.values, self.checked = {}, set()

            def handle_starttag(self, tag, attrs):
                """Record one ``<input>``."""
                if tag != "input":
                    return
                named = dict(attrs)
                if "name" in named:
                    self.values.setdefault(named["name"], []).append(
                        named.get("value", ""),
                    )
                    if "checked" in named:
                        self.checked.add(named["name"])

        parser = _Inputs()
        parser.feed(page.decode())
        return parser.values, parser.checked

    @pytest.mark.parametrize(("stated_on", "term", "originated", "refusal"), [
        # The schema's: a stated day after today (2026-03-20).
        ("2026-03-21", "60", "2025-01-01",
         b"Please correct the highlighted errors"),
        # The term cap's: over the Auto Loan type's 120 months.
        ("2026-03-01", "121", "2025-01-01", b"Term cannot exceed 120 months"),
        # The pre-origination one: a stated day before the origination.
        ("2024-12-31", "60", "2025-01-01",
         b"Balance date cannot be before the loan"),
        # The tracking-start one (ruling R-R115): on or after the Feb 27
        # payment.
        ("2026-03-01", "60", "2025-01-01",
         b"A payment into this loan already moved money on Feb 27"),
        # The loan's start one (card step#2436, ruling#4040): an
        # origination on the Feb 27 payment's own day.
        ("2026-03-01", "60", "2026-02-27",
         b"This loan cannot start on 2026-02-27"),
    ])
    def test_a_refused_setup_comes_back_as_typed(
        self, auth_client, seed_user, seed_periods, stated_on, term, originated, refusal,
    ):
        """Every refusal the form itself can remedy re-renders every field as typed.

        Review 7c of plan step recurrence:R16-c-2: the refused form came back
        with the first showing's defaults -- the account's own balance under
        "Balance today", today's date, a blank principal, origination, rate
        and term, payment day 1, the ARM box clear -- so following a refusal
        by changing only the date re-submitted a prefilled balance (a
        prefilled 0.00 configured a loan owing $0.00).  Each value is read off
        its own input (review 7d: a value echoed into the wrong box must not
        pass), and each typed value differs from its default, so an echo of
        the defaults fails.  The answers that redirect instead are
        render_loan_setup's docstring's to list, not repeated here.
        """
        account = self._unconfigured_auto_loan(
            seed_user, "Refused As Typed", opened_on=date(2026, 1, 2),
        )
        create_settled_transfer(
            seed_user, seed_user["account"], account,
            seed_periods[4], amount=Decimal("500.00"),
            settled_on=date(2026, 2, 27),
        )
        db.session.commit()
        typed = {
            **self._setup_form(stated_on, origination_date=originated),
            "term_months": term, "is_arm": "true",
        }

        resp = auth_client.post(
            f"/accounts/{account.id}/loan/setup", data=typed,
        )
        assert resp.status_code == 200
        assert refusal in resp.data
        values, checked = self._inputs(resp.data)
        assert {field: values.get(field) for field in typed} == {
            field: [value] for field, value in typed.items()
        }
        assert "is_arm" in checked
        assert db.session.query(LoanParams).filter_by(
            account_id=account.id,
        ).count() == 0

    @pytest.mark.usefixtures("seed_periods")
    def test_a_refused_setup_leaves_an_arm_box_posted_false_unchecked(
        self, auth_client, seed_user,
    ):
        """Only the box's own posted value checks it on the way back (review 7d).

        The form's box posts ``true`` or nothing; a hand-built ``is_arm=false``
        is not ARM, and echoing it by its string's truthiness re-rendered the
        box checked, so a re-submit would have made the loan ARM.
        """
        account = self._unconfigured_auto_loan(
            seed_user, "Posted False", opened_on=date(2026, 1, 2),
        )
        resp = auth_client.post(
            f"/accounts/{account.id}/loan/setup",
            data={**self._setup_form("2026-03-21"), "is_arm": "false"},
        )
        assert resp.status_code == 200
        assert b"Please correct the highlighted errors" in resp.data
        values, checked = self._inputs(resp.data)
        # The as-typed render, not the first showing's (which never checks
        # the box either): the refused day came back.
        assert values.get("anchor_date") == ["2026-03-21"]
        assert values.get("is_arm") == ["true"]
        assert "is_arm" not in checked
