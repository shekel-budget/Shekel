"""A read pass loads a loan's terms ONCE, whatever the request asks of them.

Plan step ``recurrence:R16-f``, finding **REC-559**: a pass's loan calendars are
the one holder of a loan's contract (:class:`app.services.loan_ledger
.LoanContract`), read by its walk, its payment pricer, its resolved payment and
rate, the loan page's rate history and escrow card, and the savings page's
tiles.  Each of those loaded the terms for itself before: one loan page built
its loan's rate periods twice and read its rate history and its escrow lines
three times each.

Each request below is graded on five counts: the builds of the loan's rate
periods, and the statements reading each of the four tables its contract is
stored in beside its params.  The params are not counted: the route's ownership
gate reads the row before any pass exists.

**A count cannot tell one holder from two that happen to share a row**, so
:class:`TestEveryReaderHoldsTheSameContract` asserts the identity the counts
rest on.
"""

import re
from collections import Counter
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import event

from app.enums import AcctTypeEnum
from app.extensions import db as _db
from app.services.balance_at import BalanceContext
from app.services.balance_at._resolution import resolved_loan
from app.services.loan_ledger import _periods

from tests._test_helpers import (
    add_escrow_line,
    create_loan_account,
    create_settled_transfer,
    freeze_today,
    loan_params_for,
    LoanSpec,
)

_TODAY = date(2026, 3, 20)
_PERIOD_BUILDS = "rate period builds"
#: The tables a loan's contract is stored in, its params apart.
_CONTRACT_TABLES = (
    "rate_history",
    "escrow_lines",
    "escrow_component_versions",
    "loan_anchor_events",
)
#: What one read pass costs: one build, and one statement a table.
_ONE_PASS = dict.fromkeys((_PERIOD_BUILDS, *_CONTRACT_TABLES), 1)


@pytest.fixture(name="loan")
def _loan(app, db, seed_user, seed_periods, monkeypatch):  # pylint: disable=unused-argument
    """Return an ARM with one escrow line and one settled payment, read Mar 20.

    Pylint: ``unused-argument`` -- ``app`` is the context the rows are made in.
    """
    freeze_today(monkeypatch, _TODAY)
    account = create_loan_account(
        seed_user, db.session,
        LoanSpec(
            name="Counted Mortgage", principal=Decimal("240000.00"), rate=Decimal("0.06000"),
            term=360, origination_date=date(2026, 1, 1), account_type=AcctTypeEnum.MORTGAGE,
        ),
    )
    loan_params_for(db.session, account.id).is_arm = True
    add_escrow_line(
        db.session, account.id, "Property Tax", Decimal("7200.00"),
    )
    create_settled_transfer(
        seed_user, db.session, seed_user["account"], account,
        seed_periods[3], amount=Decimal("2038.92"),
        settled_on=date(2026, 2, 13),
    )
    db.session.commit()
    return account


@pytest.fixture(name="counted")
def _counted(monkeypatch):
    """Return a runner: ``counted(fn)`` is ``(fn's answer, what it loaded)``.

    The build is counted where every route to it passes
    (``_periods._loan_terms_from``), whatever name it was reached by.
    """
    counts = Counter()
    # Pylint: ``protected-access`` -- the one private function every build of
    # a loan's periods passes through IS what is counted.
    real_build = _periods._loan_terms_from  # pylint: disable=protected-access

    def _build(*args, **kwargs):
        counts[_PERIOD_BUILDS] += 1
        return real_build(*args, **kwargs)

    monkeypatch.setattr(_periods, "_loan_terms_from", _build)

    def _on_statement(_conn, _cursor, statement, *_rest):
        table = re.search(r"^SELECT\b.*?\bFROM budget\.(\w+)", statement, re.S)
        if table and table.group(1) in _CONTRACT_TABLES:
            counts[table.group(1)] += 1

    def _run(call):
        counts.clear()
        event.listen(_db.engine, "before_cursor_execute", _on_statement)
        try:
            answer = call()
        finally:
            event.remove(_db.engine, "before_cursor_execute", _on_statement)
        return answer, {key: counts[key] for key in _ONE_PASS}

    return _run


class TestAPageLoadsALoansTermsOnce:
    """One GET is one read pass, so one load of the loan's contract."""

    @pytest.mark.parametrize("path", [
        "/accounts/{loan}/loan",
        "/accounts/{loan}/loan/schedule",
        "/savings",
        "/debt-strategy",
    ])
    def test_a_get_loads_them_once(self, auth_client, loan, counted, path):
        """The loan page, its schedule, the savings page and the debt strategy."""
        response, loaded = counted(
            lambda: auth_client.get(path.format(loan=loan.id)),
        )

        assert response.status_code == 200
        assert loaded == _ONE_PASS

    def test_the_count_sees_a_second_pass(self, loan, counted, seed_user):
        """The control: two passes over the same loan count two of everything."""
        def _two_passes():
            for _ in range(2):
                ctx = BalanceContext.build(seed_user["user"].id)
                resolved_loan(loan, ctx)
                ctx.loan_walk(loan)

        _none, loaded = counted(_two_passes)

        assert loaded == dict.fromkeys(_ONE_PASS, 2)


class TestAWriteLoadsALoansTermsOncePerPass:
    """A write is judged on one pass and its answer rendered from another.

    The first is built before the write and the second after its commit, so
    two is the floor for a write the loan's records judge, and one for a write
    nothing judges.
    """

    def test_an_escrow_change_is_judged_on_one_and_rendered_from_one(
        self, auth_client, loan, counted,
    ):
        """The card comes back off ONE pass: it took two, one for the total."""
        line = add_escrow_line(
            _db.session, loan.id, "Insurance", Decimal("1200.00"),
        ).line_id
        _db.session.commit()

        response, loaded = counted(lambda: auth_client.post(
            f"/accounts/{loan.id}/loan/escrow/{line}/version",
            data={"annual_amount": "2400.00", "effective_date": "2026-09-01"},
        ))

        assert response.status_code == 200
        assert loaded[_PERIOD_BUILDS] == 2
        assert loaded["rate_history"] == 2
        assert loaded["loan_anchor_events"] == 2

    def test_a_rate_change_is_rendered_from_one(
        self, auth_client, loan, counted,
    ):
        """The band and the rate card beside it read one pass: they took two."""
        response, loaded = counted(lambda: auth_client.post(
            f"/accounts/{loan.id}/loan/rate",
            data={"effective_date": "2026-04-01", "interest_rate": "7.000"},
        ))

        assert response.status_code == 200
        assert loaded == _ONE_PASS
        # The card shows the rate the write added, so the one load is the
        # commit's and not one made before it.
        assert b"7.000%" in response.data

    def test_a_repeated_rate_is_answered_with_no_baseline_scenario(
        self, auth_client, db, seed_user, loan,
    ):
        """A rate already on file re-renders the card, and needs no scenario.

        The loan's terms are scoped to none, so the card an owner without a
        baseline gets back is the loan's own rather than the repair page.
        """
        seed_user["scenario"].is_baseline = False
        db.session.commit()

        response = auth_client.post(
            f"/accounts/{loan.id}/loan/rate",
            data={"effective_date": "2026-01-01", "interest_rate": "7.000"},
        )

        assert response.status_code == 200
        assert b"6.000%" in response.data
        assert b"7.000%" not in response.data


class TestEveryReaderHoldsTheSameContract:
    """The walk, the pricer, the resolver and the accessor read one object."""

    def test_the_readers_share_one_contract(self, loan, seed_user):
        """The rows and the rate periods are the same instances everywhere."""
        ctx = BalanceContext.build(seed_user["user"].id)

        contract = ctx.loan_contract(loan)
        resolved = resolved_loan(loan, ctx)

        assert ctx.loan_contract(loan) is contract
        assert resolved.params is contract.params
        assert resolved.anchor_facts is contract.anchor_facts
        # Pylint: ``protected-access`` -- that the pricer holds this very
        # contract is the fact under test, and nothing public says it.
        terms = ctx.amounts().loans._terms  # pylint: disable=protected-access
        assert terms.contract_of(loan.id) is contract

    def test_an_account_that_is_no_loan_has_an_empty_contract(
        self, seed_user,
    ):
        """No params: no calendar and no stated balance, and nothing raises."""
        ctx = BalanceContext.build(seed_user["user"].id)

        contract = ctx.loan_contract(seed_user["account"])

        assert contract.params is None
        assert contract.calendar is None
        assert contract.anchor_facts == []
        assert contract.rate_history == []
        assert contract.escrow_lines == []
