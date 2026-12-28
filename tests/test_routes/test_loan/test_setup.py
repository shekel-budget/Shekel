"""Loan route tests: the loan setup door (creating a loan's parameters).

Split from ``tests/test_routes/test_loan.py`` by ``tools/split`` (ruling R-BAL301).
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.loan_params import LoanParams
from app.models.loan_features import RateHistory
from app.models.ref import AccountType
from app.services import account_service

from tests._ledger_reads import posted_loan_balance_at
from tests._test_helpers import make_transfer_template, state_end

from ._helpers import _create_auto_loan


# ── Setup / Create Params Tests ──────────────────────────────────────


class TestLoanSetup:
    """Tests for initial loan parameter setup."""

    @pytest.mark.parametrize("type_name", ["Auto Loan", "Mortgage"])
    @pytest.mark.usefixtures("seed_periods")
    def test_create_params(self, auth_client, seed_user, type_name):
        """POST valid params creates LoanParams record."""
        loan_type = db.session.query(AccountType).filter_by(name=type_name).one()
        account = account_service.create_account(
            account_service.AccountSpec(
                user_id=seed_user["user"].id,
                account_type_id=loan_type.id,
                name=f"Setup {type_name}",
                anchor_balance=Decimal("0"),
            ),
        )
        db.session.add(account)
        db.session.commit()

        resp = auth_client.post(
            f"/accounts/{account.id}/loan/setup",
            data={
                "original_principal": "30000.00",
                "anchor_balance": "25000.00",
                "anchor_date": "2026-03-20",
                "interest_rate": "5.000",
                "term_months": "60",
                "origination_date": "2025-01-01",
                "payment_day": "15",
            },
        )
        assert resp.status_code == 302
        assert "/loan" in resp.headers.get("Location", "")

        params = db.session.query(LoanParams).filter_by(account_id=account.id).one()
        # DH-#56: the loan's rate now lives in the origination
        # RateHistory row (effective_date == origination_date), not the
        # dropped ``LoanParams.interest_rate`` column.
        origination_rate = (
            db.session.query(RateHistory)
            .filter_by(
                account_id=account.id,
                effective_date=params.origination_date,
            )
            .one()
        )
        assert origination_rate.interest_rate == Decimal("0.05000")
        assert params.term_months == 60

    def _unconfigured_loan_with_a_recurring_transfer(self, seed_user):
        """Return ``(account, template)``: an every-paycheck transfer into a NOT-yet-configured
        Auto Loan.

        The shape ruling **R-R81** names at the setup door: the transfer's
        start is its owner's while the account is not a loan, and becomes
        the contract's the moment it is one.  The transfer is built through
        the generic fixture (no settings row), the way ``POST /transfers``
        leaves one, and committed so the request can see it.
        """
        loan_type = db.session.query(AccountType).filter_by(name="Auto Loan").one()
        account = account_service.create_account(
            account_service.AccountSpec(
                user_id=seed_user["user"].id,
                account_type_id=loan_type.id,
                name="Set Up Later",
                anchor_balance=Decimal("0"),
            ),
        )
        db.session.add(account)
        db.session.flush()
        template = make_transfer_template(db.session, seed_user, to_account=account)
        db.session.commit()
        return account, template

    @pytest.mark.usefixtures("seed_periods")
    def test_setup_after_the_transfer_exists_makes_its_start_the_contracts(
        self, auth_client, seed_user,
    ):
        """The loan-setup door derives the standing payment's start (plan step R7d-g, ruling
        **R-R81**).

        Until R7d-g the next chokepoint of any kind healed a start authored
        before the account was a loan; R7d-g-1's review measured that with
        the nine chokepoints gone nothing did until a params edit, so the
        transfer justified occurrences before the loan existed.  Setup is
        where the transfer BECOMES the loan's payment, and it derives the
        start there.  The every-paycheck rule's stored start is the payday of
        the paycheck hosting the first installment (2026-04-01 on this
        origination): the biweekly schedule from 2026-01-02 puts that in the
        paycheck opening 2026-03-27 (six fortnights on), which is what
        ``bind_rule_to_loan`` writes at create; the fixture's default start
        is the schedule's opening payday.
        """
        account, template = self._unconfigured_loan_with_a_recurring_transfer(
            seed_user,
        )
        rule = template.recurrence_rule
        owners_start = rule.newest.starts_on
        assert owners_start == date(2026, 1, 2)

        resp = auth_client.post(
            f"/accounts/{account.id}/loan/setup",
            data={
                "original_principal": "12000.00",
                "anchor_balance": "12000.00",
                "anchor_date": "2026-03-20",
                "interest_rate": "5.000",
                "term_months": "24",
                "origination_date": "2026-03-15",
                "payment_day": "1",
            },
        )
        assert resp.status_code == 302
        assert db.session.query(LoanParams).filter_by(account_id=account.id).one()

        db.session.refresh(rule)
        assert rule.newest.starts_on != owners_start
        assert rule.newest.starts_on == date(2026, 3, 27), (
            "the standing payment's start must be the payday hosting the "
            f"first installment 2026-04-01, got {rule.newest.starts_on}"
        )
        assert rule.end_date is None

    @pytest.mark.usefixtures("seed_periods")
    def test_setup_that_would_move_the_start_past_an_authored_stop_is_refused_whole(
        self, auth_client, seed_user,
    ):
        """The same refusal the params edit makes, at the door where the account becomes a loan.

        The transfer carries an owner's stop of 2026-01-16 (its second
        payday); setting the loan up with a first installment of 2026-04-01
        would lift the start past it.  The write door refuses, the setup is
        rolled back WHOLE -- no ``LoanParams`` row, the rule untouched -- and
        the flash names the transfer.
        """
        account, template = self._unconfigured_loan_with_a_recurring_transfer(
            seed_user,
        )
        rule = template.recurrence_rule
        state_end(rule, end_date=date(2026, 1, 16))
        db.session.commit()

        resp = auth_client.post(
            f"/accounts/{account.id}/loan/setup",
            data={
                "original_principal": "12000.00",
                "anchor_balance": "12000.00",
                "anchor_date": "2026-03-20",
                "interest_rate": "5.000",
                "term_months": "24",
                "origination_date": "2026-03-15",
                "payment_day": "1",
            },
            follow_redirects=True,
        )
        assert resp.status_code == 200
        body = resp.data.decode()
        assert template.name in body
        # The refusal's own remedy clause, worded once for every door since
        # plan step R7d-g-2 (ruling R-R85; it read "Archive that transfer
        # first" while the params edit was the only door that could reach it).
        assert "Set it up again without an end date, or archive it." in body
        assert db.session.query(LoanParams).filter_by(
            account_id=account.id,
        ).one_or_none() is None, "a refused setup left LoanParams behind"
        # The origination rate row is keyed by the account, not the params
        # row, so it is the one artefact a partial rollback could leave.
        assert db.session.query(RateHistory).filter_by(
            account_id=account.id,
        ).count() == 0, "a refused setup left the origination rate behind"
        # The stated balance's tracking-start is staged in the same
        # transaction (plan step R20) and rolls back with the rest.
        from app.models.loan_anchor_event import LoanAnchorEvent as _LAE  # pylint: disable=import-outside-toplevel
        assert db.session.query(_LAE).filter_by(
            account_id=account.id,
        ).count() == 0, "a refused setup left the stated balance behind"
        db.session.refresh(rule)
        assert rule.newest.starts_on == date(2026, 1, 2)
        assert rule.end_date == date(2026, 1, 16)

    @pytest.mark.usefixtures("seed_periods")
    def test_create_params_writes_no_anchor_event_and_posts_the_opening(
        self, auth_client, seed_user,
    ):
        """Setup writes NO origination LoanAnchorEvent; the ledger opening is the record.

        The read switch's final commit retired the origination event write:
        the origination anchor is synthesized from the immutable LoanParams,
        so setup leaves the event table EMPTY, and the worked-out ledger opens
        the loan from it (-original_principal on the loan's own line, so the
        confirmed-balance reader answers the full $30,000 owed).  The
        dashboard must still resolve and render -- the resolver runs on the
        synthesized facts, never a stored row.

        The balance is stated for the ORIGINATION day, so the setup door's
        own write (plan step R20: a ``tracking_start`` for a balance stated
        after origination) has nothing to record either -- the origination
        IS that assertion.  :meth:`test_setup_records_the_stated_balance_as_a_tracking_start`
        is the other half.
        """
        loan_type = (
            db.session.query(AccountType).filter_by(name="Auto Loan").one()
        )
        account = account_service.create_account(
            account_service.AccountSpec(
                user_id=seed_user["user"].id,
                account_type_id=loan_type.id,
                name="No-Event Setup Loan",
                anchor_balance=Decimal("0"),
            ),
        )
        db.session.add(account)
        db.session.commit()

        resp = auth_client.post(
            f"/accounts/{account.id}/loan/setup",
            data={
                "original_principal": "30000.00",
                "anchor_balance": "30000.00",
                "anchor_date": "2025-01-01",
                "interest_rate": "5.000",
                "term_months": "60",
                "origination_date": "2025-01-01",
                "payment_day": "15",
            },
        )
        assert resp.status_code == 302

        # No anchor event row of ANY kind was written.
        from app.models.loan_anchor_event import (  # pylint: disable=import-outside-toplevel
            LoanAnchorEvent,
        )
        assert (
            db.session.query(LoanAnchorEvent)
            .filter_by(account_id=account.id)
            .count()
        ) == 0

        # The genesis OPENING is worked out instead: the loan's lines sum to
        # the full original principal owed in the baseline scenario.
        assert posted_loan_balance_at(
            account.id, seed_user["scenario"].id, date.today(),
        ) == Decimal("30000.00")

        # And the dashboard resolves on the synthesized facts.
        page = auth_client.get(f"/accounts/{account.id}/loan")
        assert page.status_code == 200
        assert b"30,000.00" in page.data

    @pytest.mark.usefixtures("seed_periods")
    def test_post_retirement_loan_trueup_lifecycle(self, auth_client, seed_user):
        """Setup (zero events) then a true-up: the card reads the asserted value.

        The post-retirement lifecycle end-to-end through the ROUTES: a loan
        created with NO stored anchor rows at all (its balance stated for the
        origination day, so the setup door records nothing -- plan step
        R20), then a $25,000 true-up
        asserted through the dashboard form.  The true-up appends the ONE
        ``user_trueup`` event (the source document), the genesis walk books
        its TRUEUP correction so the confirmed-balance reader answers the
        asserted $25,000 (opening -30,000 + correction +5,000, negated), and
        the dashboard card renders it -- proving a loan that never had an
        origination event supports the whole assert-and-display flow.
        """
        loan_type = (
            db.session.query(AccountType).filter_by(name="Auto Loan").one()
        )
        account = account_service.create_account(
            account_service.AccountSpec(
                user_id=seed_user["user"].id,
                account_type_id=loan_type.id,
                name="Lifecycle Loan",
                anchor_balance=Decimal("0"),
            ),
        )
        db.session.add(account)
        db.session.commit()
        resp = auth_client.post(
            f"/accounts/{account.id}/loan/setup",
            data={
                "original_principal": "30000.00",
                "anchor_balance": "30000.00",
                "anchor_date": "2025-01-01",
                "interest_rate": "5.000",
                "term_months": "60",
                "origination_date": "2025-01-01",
                "payment_day": "15",
            },
        )
        assert resp.status_code == 302

        resp = auth_client.post(
            f"/accounts/{account.id}/loan/trueup",
            data={
                "anchor_balance": "25000.00",
                "anchor_date": "2025-06-01",
            },
        )
        assert resp.status_code == 302

        from app.models.loan_anchor_event import (  # pylint: disable=import-outside-toplevel
            LoanAnchorEvent,
        )
        events = (
            db.session.query(LoanAnchorEvent)
            .filter_by(account_id=account.id)
            .all()
        )
        # Exactly ONE stored row: the user's assertion.  No origination row.
        assert len(events) == 1
        assert events[0].anchor_balance == Decimal("25000.00")

        # The ledger reconciled to the asserted value...
        assert posted_loan_balance_at(
            account.id, seed_user["scenario"].id, date.today(),
        ) == Decimal("25000.00")
        # ...and the card shows it.
        page = auth_client.get(f"/accounts/{account.id}/loan")
        assert page.status_code == 200
        assert b"25,000.00" in page.data

    @pytest.mark.usefixtures("seed_periods")
    def test_create_params_already_configured(self, auth_client, seed_user):
        """POST setup when params exist redirects with info flash."""
        acct = _create_auto_loan(seed_user, db.session)
        resp = auth_client.post(
            f"/accounts/{acct.id}/loan/setup",
            data={
                "original_principal": "99999.00",
                "anchor_balance": "99999.00",
                "anchor_date": "2026-03-20",
                "interest_rate": "0.99",
                "term_months": "12",
                "origination_date": "2025-01-01",
                "payment_day": "1",
            },
        )
        assert resp.status_code == 302
        resp2 = auth_client.get(resp.headers["Location"])
        assert b"Loan parameters already configured." in resp2.data

    @pytest.mark.usefixtures("seed_periods")
    def test_create_params_term_exceeds_type_max(self, auth_client, seed_user):
        """Auto loan rejects term > 120 (type-specific max_term_months)."""
        loan_type = db.session.query(AccountType).filter_by(name="Auto Loan").one()
        account = account_service.create_account(
            account_service.AccountSpec(
                user_id=seed_user["user"].id,
                account_type_id=loan_type.id,
                name="Term Test Auto",
                anchor_balance=Decimal("0"),
            ),
        )
        db.session.add(account)
        db.session.commit()

        resp = auth_client.post(
            f"/accounts/{account.id}/loan/setup",
            data={
                "original_principal": "30000.00",
                "anchor_balance": "25000.00",
                "anchor_date": "2026-03-20",
                "interest_rate": "5.000",
                "term_months": "360",
                "origination_date": "2025-01-01",
                "payment_day": "15",
            },
        )
        assert resp.status_code == 200  # re-renders setup
        assert b"cannot exceed" in resp.data

        count = db.session.query(LoanParams).filter_by(account_id=account.id).count()
        assert count == 0

    @pytest.mark.usefixtures("seed_periods")
    def test_mortgage_allows_long_term(self, auth_client, seed_user):
        """Mortgage accepts term=360 (max_term_months=600)."""
        loan_type = db.session.query(AccountType).filter_by(name="Mortgage").one()
        account = account_service.create_account(
            account_service.AccountSpec(
                user_id=seed_user["user"].id,
                account_type_id=loan_type.id,
                name="Long Term Mortgage",
                anchor_balance=Decimal("0"),
            ),
        )
        db.session.add(account)
        db.session.commit()

        resp = auth_client.post(
            f"/accounts/{account.id}/loan/setup",
            data={
                "original_principal": "300000.00",
                "anchor_balance": "250000.00",
                "anchor_date": "2026-03-20",
                "interest_rate": "6.500",
                "term_months": "360",
                "origination_date": "2023-06-01",
                "payment_day": "1",
            },
        )
        assert resp.status_code == 302
        params = db.session.query(LoanParams).filter_by(account_id=account.id).one()
        assert params.term_months == 360
