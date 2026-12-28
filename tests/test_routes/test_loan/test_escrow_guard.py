"""Loan route tests: which escrow changes the settled payments refuse (finding REC-544).

An escrow version may not change the split of a payment already recorded, so
every escrow write is refused on or before the latest installment a recorded
payment was charged for (**ruling#3990**,
``LoanLedgerWalk.last_settled_charge_date``).  Until plan step recurrence:R16-f
the refusal reached to that payment's DUE date, so for a payment due off the
loan's day it also refused the versions dated between the two, which no
recorded payment's split reads.

The loan is $100,000.00 at 6% due the 22nd, opened 2026-01-22, with a $7,200.00
a year ($600.00 a month) tax line from that day.  February's interest is
100,000.00 x 0.06 / 12 = $500.00.  Today is 2026-03-20 (``conftest``).

The payments due ON the loan's day are ``test_escrow``'s.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import AcctTypeEnum
from app.models.escrow_line import EscrowComponentVersion, EscrowLine
from app.services.loan_ledger import walk_loan_ledger

from tests._test_helpers import (
    add_escrow_line,
    create_loan_account,
    create_settled_transfer,
    LoanSpec,
    read_pass,
)

_OPENED = date(2026, 1, 22)
_FEB_22 = date(2026, 2, 22)
_MAR_10 = date(2026, 3, 10)


@pytest.fixture(name="loan")
def _loan(seed_user, db):
    """The loan due the 22nd and its tax line, with nothing paid yet."""
    account = create_loan_account(
        seed_user, db.session,
        LoanSpec(
            name="Off-day Mortgage", principal=Decimal("100000.00"), rate=Decimal("0.06000"),
            term=360, origination_date=_OPENED, payment_day=22, account_type=AcctTypeEnum.MORTGAGE,
        ),
    )
    add_escrow_line(
        db.session, account.id, "Tax", Decimal("7200.00"), effective_date=_OPENED,
    )
    db.session.commit()
    return account


def _tax(db, loan) -> EscrowLine:
    """The loan's tax line, read back from the database."""
    db.session.expire_all()
    return db.session.query(EscrowLine).filter_by(
        account_id=loan.id, name="Tax",
    ).one()


def _add_version(db, loan, effective_date, annual="8400.00") -> int:
    """Write a version of the tax line straight to the database; return its id."""
    version = EscrowComponentVersion(
        line_id=_tax(db, loan).id, effective_date=effective_date,
        annual_amount=Decimal(annual),
    )
    db.session.add(version)
    db.session.commit()
    return version.id


def _pay(db, seed_user, loan, period, **paid) -> None:
    """Record a payment into the loan, $1,500.00 unless *paid* says otherwise."""
    create_settled_transfer(
        seed_user, db.session, seed_user["account"], loan, period,
        **{"amount": Decimal("1500.00"), **paid},
    )
    db.session.commit()


def _splits(loan, seed_user) -> list[tuple[Decimal, Decimal, Decimal]]:
    """Each recorded payment's (interest, escrow, principal) in the ledger's walk."""
    return [
        (outcome.interest, outcome.escrow, outcome.principal)
        for outcome in walk_loan_ledger(
            loan.id, seed_user["scenario"].id,
        ).settled_splits
    ]


class TestAPaymentDueOffTheLoansDay:
    """Due Mar 10, so it paid the Feb 22 installment: changes after Feb 22 are allowed."""

    _SPLIT = [(Decimal("500.00"), Decimal("600.00"), Decimal("400.00"))]

    @pytest.fixture(autouse=True)
    def _paid(self, db, seed_user, seed_periods, loan):
        """$1,500.00 due and paid Mar 10: 500.00 interest, 600.00 escrow, 400.00 principal."""
        assert seed_periods[4].start_date == date(2026, 2, 27)
        _pay(
            db, seed_user, loan, seed_periods[4],
            due_date=_MAR_10, settled_on=_MAR_10,
        )
        assert _splits(loan, seed_user) == self._SPLIT

    @pytest.mark.parametrize("effective", ["2026-02-23", "2026-03-01", "2026-03-10"])
    def test_a_change_after_its_installment_is_accepted_and_moves_no_split(
        self, auth_client, db, seed_user, loan, effective,
    ):
        """From the day after Feb 22 a new amount is recorded; the payment keeps its $600.00."""
        line_id = _tax(db, loan).id
        resp = auth_client.post(
            f"/accounts/{loan.id}/loan/escrow/{line_id}/version",
            data={"annual_amount": "8400.00", "effective_date": effective},
        )
        assert resp.status_code == 200
        assert [
            (version.effective_date.isoformat(), version.annual_amount)
            for version in sorted(
                _tax(db, loan).versions, key=lambda v: v.effective_date,
            )
        ] == [
            ("2026-01-22", Decimal("7200.00")), (effective, Decimal("8400.00")),
        ]
        assert _splits(loan, seed_user) == self._SPLIT

    @pytest.mark.parametrize("effective", ["2026-02-22", "2026-02-10"])
    def test_a_change_on_or_before_its_installment_is_refused_by_that_name(
        self, auth_client, db, loan, effective,
    ):
        """Feb 22 is the day its escrow was read on, and the refusal names that day.

        Not Mar 10: the page lists the payment under the installment it pays
        (ruling R-R108), so the message does too.
        """
        line_id = _tax(db, loan).id
        resp = auth_client.post(
            f"/accounts/{loan.id}/loan/escrow/{line_id}/version",
            data={"annual_amount": "8400.00", "effective_date": effective},
        )
        assert resp.status_code == 400
        assert resp.data.decode() == (
            "An escrow change must take effect after the installment your "
            "latest recorded payment pays (Feb 22, 2026)."
        )
        assert len(_tax(db, loan).versions) == 1

    def test_the_refused_date_would_have_moved_the_split(
        self, db, seed_user, loan,
    ):
        """Why Feb 22 itself is refused: a $700.00 version on it re-splits the payment.

        Written past the guard: escrow 700.00 for 600.00, so principal 300.00
        for 400.00.
        """
        _add_version(db, loan, _FEB_22)

        assert _splits(loan, seed_user) == [
            (Decimal("500.00"), Decimal("700.00"), Decimal("300.00")),
        ]

    def test_a_new_line_is_bounded_the_same_way(self, auth_client, db, loan):
        """A new line from Feb 22 would charge the payment; one from Feb 23 does not."""
        url = f"/accounts/{loan.id}/loan/escrow"
        form = {"name": "Insurance", "annual_amount": "1200.00"}
        refused = auth_client.post(url, data={**form, "effective_date": "2026-02-22"})
        accepted = auth_client.post(url, data={**form, "effective_date": "2026-02-23"})

        assert (refused.status_code, accepted.status_code) == (400, 200)
        insurance = db.session.query(EscrowLine).filter_by(
            account_id=loan.id, name="Insurance",
        ).one()
        assert [v.effective_date for v in insurance.versions] == [date(2026, 2, 23)]

    def test_a_version_after_its_installment_is_corrected_in_place(
        self, auth_client, db, seed_user, loan,
    ):
        """The Mar 1 version is editable, and may not be moved back onto Feb 22."""
        version_id = _add_version(db, loan, date(2026, 3, 1))
        url = f"/accounts/{loan.id}/loan/escrow/version/{version_id}/edit"

        moved_back = auth_client.post(
            url, data={"annual_amount": "9600.00", "effective_date": "2026-02-22"},
        )
        corrected = auth_client.post(
            url, data={"annual_amount": "9600.00", "effective_date": "2026-03-02"},
        )

        assert (moved_back.status_code, corrected.status_code) == (400, 200)
        db.session.expire_all()
        version = db.session.get(EscrowComponentVersion, version_id)
        assert (version.effective_date, version.annual_amount) == (
            date(2026, 3, 2), Decimal("9600.00"),
        )
        assert _splits(loan, seed_user) == self._SPLIT

    def test_the_drawer_offers_the_edit_the_route_accepts(
        self, auth_client, db, loan,
    ):
        """The page and the card a write swaps in both edit Mar 1 and freeze January.

        The two build the drawer on passes of their own, so each is asked.
        """
        frozen_id = _tax(db, loan).versions[0].id
        open_id = _add_version(db, loan, date(2026, 3, 1))
        page = auth_client.get(f"/accounts/{loan.id}/loan")
        swapped = auth_client.post(
            f"/accounts/{loan.id}/loan/escrow/{_tax(db, loan).id}/rename",
            data={"name": "Property Tax"},
        )

        for resp in (page, swapped):
            assert resp.status_code == 200
            html = resp.data.decode()
            assert f"/loan/escrow/version/{open_id}/edit" in html
            assert f"/loan/escrow/version/{frozen_id}/edit" not in html


class TestAPaymentMadeAhead:
    """Due Apr 10 and paid Mar 18: it pays the Mar 22 installment, two days from now."""

    @pytest.fixture(autouse=True)
    def _paid(self, db, seed_user, seed_periods, loan):
        """$1,500.00 for Apr 10, paid before the installment it pays has fallen."""
        _pay(
            db, seed_user, loan, seed_periods[6],
            due_date=date(2026, 4, 10), settled_on=date(2026, 3, 18),
        )

    def test_a_scheduled_change_after_its_installment_is_deletable(
        self, auth_client, db, loan,
    ):
        """Apr 1 is after Mar 22, so it may be undone; Mar 22 itself may not."""
        on_it = _add_version(db, loan, date(2026, 3, 22))
        after_it = _add_version(db, loan, date(2026, 4, 1))

        refused = auth_client.post(
            f"/accounts/{loan.id}/loan/escrow/version/{on_it}/delete",
        )
        deleted = auth_client.post(
            f"/accounts/{loan.id}/loan/escrow/version/{after_it}/delete",
        )

        assert (refused.status_code, deleted.status_code) == (400, 200)
        assert b"settled payment" in refused.data
        assert [
            version.effective_date for version in sorted(
                _tax(db, loan).versions, key=lambda v: v.effective_date,
            )
        ] == [_OPENED, date(2026, 3, 22)]

    def test_the_line_cannot_be_removed_until_the_installment_passes(
        self, auth_client, db, seed_user, loan,
    ):
        """Removing it today, Mar 20, would zero the Mar 22 escrow the payment cleared."""
        before = _splits(loan, seed_user)
        resp = auth_client.post(
            f"/accounts/{loan.id}/loan/escrow/{_tax(db, loan).id}/delete",
        )

        assert resp.status_code == 400
        assert b"latest recorded payment pays (Mar 22, 2026)" in resp.data
        assert not any(version.is_removed for version in _tax(db, loan).versions)
        assert _splits(loan, seed_user) == before


class TestWhatDoesNotBoundAChange:
    """Payments that were charged for no installment, or for none yet."""

    def test_a_line_is_removable_once_the_installment_has_passed(
        self, auth_client, db, seed_user, seed_periods, loan,
    ):
        """Paid Mar 18 for Mar 21, which is in February's interval: removable on Mar 20.

        The payment's due date is still ahead, and the installment it pays,
        Feb 22, is not.  Its split keeps the $600.00.
        """
        _pay(
            db, seed_user, loan, seed_periods[5],
            due_date=date(2026, 3, 21), settled_on=date(2026, 3, 18),
        )
        resp = auth_client.post(
            f"/accounts/{loan.id}/loan/escrow/{_tax(db, loan).id}/delete",
        )

        assert resp.status_code == 200
        assert [
            version.effective_date for version in _tax(db, loan).versions
            if version.is_removed
        ] == [date(2026, 3, 20)]
        assert _splits(loan, seed_user) == [
            (Decimal("500.00"), Decimal("600.00"), Decimal("400.00")),
        ]

    def test_a_payment_before_the_first_installment_bounds_nothing(
        self, auth_client, db, seed_user, seed_periods, loan,
    ):
        """Due Feb 10: all principal, no escrow read, so a Feb 1 change is allowed."""
        all_principal = [(Decimal("0.00"), Decimal("0.00"), Decimal("1500.00"))]
        _pay(
            db, seed_user, loan, seed_periods[2],
            due_date=date(2026, 2, 10), settled_on=date(2026, 2, 10),
        )
        assert _splits(loan, seed_user) == all_principal

        resp = auth_client.post(
            f"/accounts/{loan.id}/loan/escrow/{_tax(db, loan).id}/version",
            data={"annual_amount": "8400.00", "effective_date": "2026-02-01"},
        )

        assert resp.status_code == 200
        assert _splits(loan, seed_user) == all_principal

    def test_an_owner_with_no_baseline_scenario_can_still_record_escrow(
        self, auth_client, db, seed_user, loan,
    ):
        """Recorded payments live in the baseline scenario: without one there are none.

        Escrow is a term of the loan, not of a scenario, so the change is
        recorded and the card comes back, rather than the repair page a read
        that needs the scenario answers with.
        """
        seed_user["scenario"].is_baseline = False
        db.session.commit()

        resp = auth_client.post(
            f"/accounts/{loan.id}/loan/escrow/{_tax(db, loan).id}/version",
            data={"annual_amount": "8400.00", "effective_date": "2026-02-01"},
        )

        assert resp.status_code == 200
        # $8,400.00 a year is $700.00 a month, in effect since Feb 1.
        assert b"$700.00/mo" in resp.data
        assert [
            version.effective_date for version in sorted(
                _tax(db, loan).versions, key=lambda v: v.effective_date,
            )
        ] == [_OPENED, date(2026, 2, 1)]

    def test_an_installment_skipped_ahead_bounds_from_its_own_day(
        self, auth_client, db, seed_user, seed_periods, loan,
    ):
        """Apr 22 closed at $0.00 on Mar 18: an Apr 1 change still applies to it.

        No cash is frozen against it and it has not fallen due, so until Apr 22
        the bound is the Feb 22 installment the last real payment paid.  Read
        on Apr 22 the skip has happened, and the bound is that installment.
        """
        _pay(
            db, seed_user, loan, seed_periods[4],
            due_date=_MAR_10, settled_on=_MAR_10,
        )
        _pay(
            db, seed_user, loan, seed_periods[7],
            due_date=date(2026, 4, 22), settled_on=date(2026, 3, 18),
            settled_amount=Decimal("0.00"),
        )

        def bound_on(day: date) -> date | None:
            """The bound a pass on *day* reads."""
            return read_pass(
                loan, seed_user["scenario"], day,
            ).loan_walk(loan).last_settled_charge_date

        assert [bound_on(date(2026, 4, day)) for day in (21, 22)] == [
            _FEB_22, date(2026, 4, 22),
        ]
        resp = auth_client.post(
            f"/accounts/{loan.id}/loan/escrow/{_tax(db, loan).id}/version",
            data={"annual_amount": "8400.00", "effective_date": "2026-04-01"},
        )
        assert resp.status_code == 200
