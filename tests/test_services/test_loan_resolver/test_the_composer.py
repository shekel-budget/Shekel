"""The payoff composer: the confirmed rows it reads off the view, the keywords it no longer
takes and its purity; and which of a loan's anchors governs.

**The composer projected the contract until plan step recurrence:R16-f** (ruling
**R-R53**), and the cases that graded that projection went with it or moved onto
the one replay with their figures unchanged:

* C13-11's twelve-installment loan paying off on Jan 1 2027 with $327.96 of interest
  is the contract from origination's (``test_the_contract_line``).
* ``TestTheReplayProjectionCutIsTheSettledDay`` (finding N-187's early settled
  payment) is the contract line's start (``test_the_contract_line_start``'s
  ``TestTheLineStartsAfterAnEarlySettledPayment``).
* ``test_empty_anchor_events_raises_value_error`` retired: it pinned
  ``resolve_loan`` raising on an empty anchor list, which only the composer's
  no-view seed read, and the resolver reads the loan's terms and rates alone now.
* ``TestConfirmedLedgerView``'s two cases retired: they pinned the view's balance
  seeding the resolver's schedule and the composer's contractual forward, and
  neither exists.  What the composer does with a view is
  :meth:`TestComputePayoffScenarios.test_the_rows_are_the_views`.
"""

import inspect
import io
import tokenize
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.services import loan_resolver
from app.services.loan_resolver import (
    ConfirmedLedgerView,
    LoanInputs,
    compute_payoff_scenarios,
)

from ._helpers import (
    FakeLoanParams,
    FakeAnchorEvent,
    _rate_feed,
)


def test_latest_anchor_breaks_tie_by_created_at():
    """Two anchors on the same date: latest created_at wins.

    Mirrors the ORM ``backref(order_by="anchor_date DESC, created_at DESC")``
    so a same-day correction (operator typed the wrong number, hit
    save, fixed it, saved again -- both with the same anchor_date)
    deterministically prefers the later row.  *It also read the composer's
    no-view contract line off the later anchor's balance until plan step
    recurrence:R16-f deleted that line.*
    """
    params = FakeLoanParams(
        origination_date=date(2026, 1, 1),
        term_months=360,
        original_principal=Decimal("300000.00"),
        interest_rate=Decimal("0.06"),
        payment_day=1,
    )
    earlier = FakeAnchorEvent(
        anchor_date=date(2026, 6, 1),
        anchor_balance=Decimal("280000.00"),
        created_at=datetime(2026, 6, 1, 9, 0, tzinfo=timezone.utc),
    )
    later = FakeAnchorEvent(
        anchor_date=date(2026, 6, 1),
        anchor_balance=Decimal("275000.00"),
        created_at=datetime(2026, 6, 1, 9, 0, tzinfo=timezone.utc)
                   + timedelta(seconds=5),
    )

    inputs = LoanInputs(params, [earlier, later], _rate_feed(params))

    assert loan_resolver.select_latest_anchor(inputs.anchor_events) is later


class TestComputePayoffScenarios:
    """C3-1..C3-15: scenario composer in loan_resolver.

    Pins the composer's standing invariants: it hands back the confirmed
    view's rows, it takes no extra, no plan, no evaluation date and no loan
    inputs, and it is pure.  *Its history, starting-balance, first-row-date,
    row-dating, temporal-gap and ARM-anchor tests (C3-1, C3-2, C3-3, C3-5,
    C3-11, C3-14 and the due-date regression) graded the deleted replay's rows
    and start, and went with it at plan step recurrence:R16-e (ruling
    plan#3382): the view supplies the rows now (``test_confirmed_view``), and
    the start is ``test_the_contract_line_start``'s.*
    """

    def test_the_rows_are_the_views(self):
        """The view's rows are the history verbatim, and no view has none.

        A ``None`` view is the seam's answer for a pass with no baseline
        scenario and for a loan not yet originated by the read
        (``balance_at.confirmed_view``); there is no record to read rows off.
        """
        history = [SimpleNamespace(is_confirmed=True)]
        view = ConfirmedLedgerView(
            balance=Decimal("9994.40"), history_rows=history,
            last_recorded_on=date(2026, 2, 1),
        )

        assert compute_payoff_scenarios(
            confirmed_view=view,
        ).history_rows == history
        assert compute_payoff_scenarios(confirmed_view=None).history_rows == []

    def test_the_composer_takes_no_extra_and_no_plan(self):
        """R7d-g-3 and R16-f: the composer reads the record; the fold walks the plan.

        Until plan step R7d-g-3 this composer took a loan-level
        ``extra_principal`` (Leaf A deleted it: a projected row's cash
        carries its own definition's extra through amount rule 4, so the
        composer adding one again paid it twice on every row-covered month)
        and the lever's ``extra_monthly`` beside a ``monthly_override`` of the
        projected rows (ruling **R-R88** deleted both: the balance seam's plan
        fold is the one walk of what a loan is projected to pay).  ``as_of``
        went with the replay it bounded at plan step recurrence:R16-e, and
        ``loan_inputs`` with the contractual forward it fed at plan step
        recurrence:R16-f (ruling **R-R53**).  None of the four keywords
        exists, so a re-threading cannot land silently.  *It also pinned the
        forward's rows extra-free at the contractual P&I until R16-f: the
        contract line bills each installment's level P&I by construction
        (``test_the_contract_line``'s
        ``test_each_installment_bills_its_pi_and_escrow_and_the_last_closes``).*
        """
        for gone in ("extra_principal", "extra_monthly", "as_of", "loan_inputs"):
            with pytest.raises(TypeError, match=gone):
                compute_payoff_scenarios(
                    confirmed_view=None, **{gone: Decimal("500.00")},
                )

    def test_composer_is_pure(self):
        """C3-12: compute_payoff_scenarios source has no Flask / db references.

        The composer lives in ``loan_resolver`` (the resolver itself
        was already locked pure at C13-8); this assertion focuses on
        the composer's own body to catch a future refactor that
        sneaks a ``db.session.query`` or ``current_user`` into
        scenario composition.  Composing scenarios requires only
        plain data; any I/O dependency would break test/task contexts
        where no app context is available.
        """
        source = inspect.getsource(compute_payoff_scenarios)
        code_tokens = []
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if tok.type in (tokenize.STRING, tokenize.COMMENT):
                continue
            if tok.type == getattr(tokenize, "FSTRING_MIDDLE", -1):
                continue
            code_tokens.append(tok.string)
        code_only = " ".join(code_tokens)
        for marker in (
            "from flask", "import flask", "current_user",
            "db.session", "request.", "session[",
        ):
            assert marker not in code_only, (
                f"compute_payoff_scenarios references {marker!r} in "
                f"executable code; the composer must remain pure."
            )
