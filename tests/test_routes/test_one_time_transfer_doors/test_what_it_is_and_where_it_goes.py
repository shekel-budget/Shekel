"""A one-time transfer's doors: what it is, its birth, the discardable count, and what carries it.
"""

import io
import operator
import pathlib
import re
import tokenize
from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import AcctTypeEnum, AmountSourceEnum, StatusEnum
from app.exceptions import PayPeriodDiscardRequired
from app.extensions import db
from app.models.amount_ownership import AmountOwnership
from app.models.paycheck_line import PaycheckLine
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import carry_forward_service, pay_period_admin, transfer_service
from app.services.balance_at import BalanceContext
from tests._test_helpers import create_loan_account, freeze_today, LoanSpec, transfer_amount
from tests.test_routes._row_cards import one_time_transfer, submit_transfer_card

from ._helpers import _savings, _recurring, _future


class TestTheAccessors:
    """``recurs`` on the three definition kinds, and ``is_placed`` on the row."""

    def test_the_transfer_twin_answers_by_its_definitions_rule(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """A one-time transfer does not recur and is placed; a recurring one is the reverse."""
        with app.app_context():
            savings = _savings(seed_user)
            one_time = one_time_transfer(
                auth_client, seed_user, savings, _future(seed_periods_today)[0],
            )
            recurring = _recurring(seed_user, savings, seed_periods_today[0])
            assert one_time.template.recurs is False
            assert recurring.template.recurs is True
            assert (one_time.recurs, one_time.is_placed) == (False, True)
            assert (recurring.recurs, recurring.is_placed) == (True, False)

    def test_an_ad_hoc_transfer_is_neither(
        self, app, seed_user, seed_periods_today,
    ):
        """A transfer with no definition does not recur and is not placed."""
        with app.app_context():
            savings = _savings(seed_user)
            xfer = Transfer(
                user_id=seed_user["user"].id,
                from_account_id=seed_user["account"].id,
                to_account_id=savings.id,
                pay_period_id=seed_periods_today[0].id,
                scenario_id=seed_user["scenario"].id,
                status_id=ref_cache.status_id(StatusEnum.PROJECTED),
            )
            assert (xfer.recurs, xfer.is_placed) == (False, False)

    def test_a_paycheck_line_answers_by_its_rule(self, app):
        """A paycheck line with no rule does not recur."""
        with app.app_context():
            line = PaycheckLine()
            assert line.recurs is False

    @pytest.mark.parametrize("model, name", [
        (Transfer, "recurs"), (Transfer, "is_placed"),
        (TransferTemplate, "recurs"), (PaycheckLine, "recurs"),
    ])
    def test_the_class_level_name_refuses_to_key_a_query(self, model, name):
        """A ``DerivedFlag``: ``filter_by(recurs=True)`` fails to BUILD."""
        pytest.raises(
            TypeError, operator.eq, getattr(model, name), True,
        ).match("per-row derivation")


class TestBirth:
    """The one producer: given no day it states none and answers none (step#6536)."""

    def test_a_one_time_transfer_given_no_day_states_none(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Made with no day, it states none and is due on its payday at ``$500.00``."""
        with app.app_context():
            savings = _savings(seed_user)
            period = _future(seed_periods_today)[0]
            xfer = one_time_transfer(auth_client, seed_user, savings, period)
            assert xfer.due_date == period.start_date
            assert xfer.stated_due_date is None
            assert xfer.occurs_on is None
            assert xfer.is_override is False
            assert xfer.amount_source_id == ref_cache.amount_source_id(
                AmountSourceEnum.TEMPLATE,
            )
            assert transfer_amount(xfer) == Decimal("500.00")


class TestTheDiscardableCount:
    """BAL-492's transfer half: ``count_lost_items`` loads and asks."""

    def test_a_one_time_transfer_in_the_tail_requires_confirm(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """A transfer no rule would write back is counted, link or not.

        The arm read ``transfer_template_id IS NULL`` in SQL, so this
        transfer -- linked, Projected, unflagged -- was counted REGENERABLE
        and truncate promised it back.  It counts as ONE (its two shadows are
        excluded from the transaction arm by ``transfer_id IS NULL``).
        """
        with app.app_context():
            savings = _savings(seed_user)
            future = _future(seed_periods_today)
            one_time_transfer(auth_client, seed_user, savings, future[2])
            user_id = seed_user["user"].id
            with pytest.raises(PayPeriodDiscardRequired) as excinfo:
                pay_period_admin.truncate_pay_periods(
                    user_id, keep_through_period_id=future[1].id,
                )
            assert excinfo.value.count == 1

    def test_a_recurring_transfer_in_the_tail_still_needs_none(
        self, app, seed_user, seed_periods_today,
    ):
        """THE CONTROL: the engine's transfer is regenerable."""
        with app.app_context():
            savings = _savings(seed_user)
            future = _future(seed_periods_today)
            _recurring(seed_user, savings, future[2])
            user_id = seed_user["user"].id
            deleted = pay_period_admin.truncate_pay_periods(
                user_id, keep_through_period_id=future[1].id,
            )
            db.session.commit()
            assert deleted >= 1


class TestCarryForward:
    """BAL-493's third writer: the transfer move flags only a recurring one."""

    def test_a_one_time_transfer_is_carried_whole_and_follows_its_paycheck(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Carried forward, it is due on the next payday and is not marked changed."""
        with app.app_context():
            savings = _savings(seed_user)
            future = _future(seed_periods_today)
            xfer = one_time_transfer(auth_client, seed_user, savings, future[0])
            count = carry_forward_service.carry_forward_unpaid(
                future[0].id, future[1].id, seed_user["scenario"].id,
                balance_ctx=BalanceContext.build(seed_user["user"].id),
            )
            db.session.commit()
            assert count == 1
            db.session.refresh(xfer)
            assert xfer.pay_period_id == future[1].id
            assert xfer.is_override is False
            assert (xfer.due_date, xfer.occurs_on) == (future[1].start_date, None)


class TestAOneTimePaymentIntoALoan:
    """R-BAL93's loan clause: the day a move leaves it due IS the installment graded.

    ``seed_periods`` is a fixed biweekly schedule from 2026-01-02; today is
    frozen at 2026-03-01 (inside it, ahead of the loan) so the card's period
    select offers the paychecks the case moves between.  The mortgage
    originates 2026-04-15: a one-time payment placed in the 05-08 paycheck
    with no day (due 05-08) and moved to the 04-10 paycheck is due 04-10, which
    is at or before origination, so ruling **R-C** refuses the MOVE -- the
    installment moved with the paycheck, as re-dating it by hand would.  Graded on
    the day it STATES, which is none, the guard would read the loan's own monthly
    day.
    """

    @pytest.fixture(autouse=True)
    def _frozen(self, monkeypatch):
        """Hold today at 2026-03-01."""
        freeze_today(monkeypatch, date(2026, 3, 1))

    def test_a_move_whose_re_placed_date_precedes_origination_is_refused(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """A loan from 2026-04-15 refuses a move due 2026-04-10; it stays due 2026-05-08."""
        with app.app_context():
            mortgage = create_loan_account(
                seed_user, db.session,
                LoanSpec(
                    name="Mortgage", principal=Decimal("200000.00"), rate=Decimal("0.05000"),
                    term=360, origination_date=date(2026, 4, 15), payment_day=1,
                    account_type=AcctTypeEnum.MORTGAGE,
                ),
            )
            db.session.commit()
            after = seed_periods[9]
            before = seed_periods[7]
            assert after.start_date == date(2026, 5, 8)
            assert before.start_date == date(2026, 4, 10)
            xfer = one_time_transfer(
                auth_client, seed_user, mortgage, after, name="Extra principal",
            )
            assert xfer.due_date == date(2026, 5, 8)

            resp = submit_transfer_card(auth_client, xfer, pay_period_id=str(before.id))

            assert resp.status_code == 400, resp.data
            assert b"before it originates" in resp.data
            assert b"2026-04-10" in resp.data
            db.session.refresh(xfer)
            assert xfer.pay_period_id == after.id
            assert (xfer.due_date, xfer.occurs_on) == (date(2026, 5, 8), None)


class TestTheDoorsKeepTheAdHocShape:
    """Until X-ci-3 an ad-hoc transfer keeps every act it had (0 exist on production)."""

    def test_an_ad_hoc_transfers_typed_figure_is_its_own_and_unflagged(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Its ``$75.00`` retyped as ``$80.00`` is its own figure, with no source and no mark."""
        with app.app_context():
            savings = _savings(seed_user)
            xfer = transfer_service.create_transfer(
                transfer_service.TransferSpec(
                    user_id=seed_user["user"].id,
                    from_account_id=seed_user["account"].id,
                    to_account_id=savings.id,
                    pay_period_id=_future(seed_periods_today)[0].id,
                    scenario_id=seed_user["scenario"].id,
                    amount_ownership=AmountOwnership.own(Decimal("75.00")),
                    status_id=ref_cache.status_id(StatusEnum.PROJECTED),
                    category_id=seed_user["categories"]["Rent"].id,
                    name="Ad hoc",
                ),
            )
            db.session.commit()
            resp = submit_transfer_card(auth_client, xfer, amount="80.00")
            assert resp.status_code == 200, resp.data
            db.session.refresh(xfer)
            assert xfer.amount == Decimal("80.00")
            assert xfer.amount_source_id is None
            assert xfer.is_override is False
            assert xfer.occurs_on is None


def _code_lines_matching(pattern, path):
    """Return *path*'s CODE lines matching *pattern* -- strings and comments blanked.

    A ``code`` census filter over one file: a docstring naming the old
    spelling is prose, not a use of it.
    """
    source = path.read_text()
    by_line = {}
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        if tok.type in (tokenize.STRING, tokenize.COMMENT, tokenize.FSTRING_MIDDLE):
            continue
        by_line.setdefault(tok.start[0], []).append(tok.string)
    return [
        line for line, tokens in sorted(by_line.items())
        if pattern.search(" ".join(tokens))
    ]


def test_the_census_reads_three_accessor_bodies():
    """The step's marker, re-run here: every no-cadence site reads ``recurs``.

    Twelve code lines spelled ``recurrence_rule is (not) None`` on the base
    tree; the three left are the accessor bodies, one per definition kind
    (R-BAL97).  This pins the ANSWER, so a fourth spelling fails here.
    """
    pattern = re.compile(r"recurrence_rule is (not )?None")
    hits = {
        str(path): lines
        for path in pathlib.Path("app").rglob("*.py")
        if (lines := _code_lines_matching(pattern, path))
    }
    assert {path: len(lines) for path, lines in hits.items()} == {
        "app/models/paycheck_line.py": 1,
        "app/models/transaction_template.py": 1,
        "app/models/transfer_template.py": 1,
    }
