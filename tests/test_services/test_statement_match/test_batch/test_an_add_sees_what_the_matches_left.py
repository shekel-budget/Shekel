"""One press: its ADDs are checked against the books as its matches left them.

The rows a press may name are read once, before anything is written, and read
again after its matches when it also adds (a Decision on step#6233).  A match
changes what is on offer in three ways: the bill it paid is no longer a plan, an
envelope the money had been carried into is worth something else, and so is a card's
payment worked out from what the card owes.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.services import carry_forward_service
from app.services.balance_at import BalanceContext
from app.services.statement_match import (
    Consent,
    PurchaseCreation,
    ReviewScope,
    ReviewedBatch,
    apply_reviewed,
)
from tests._card_charges import plan_charge
from tests._card_payments import payday_payoff, payment_due
from tests._card_terms import a_visa
from tests._empty import EMPTY_TUPLE
from tests._filed_lines import an_envelope
from tests._ledger_rows import a_purchase, a_transaction
from tests._match_submission import a_submission
from tests._review_pass import a_scope, as_shown
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import a_later_period, generate_row_of


_SHOP = "Food Lion"


def _add_into(line, envelope):
    """Return the ADD filing *line* in *envelope*, nothing answered for."""
    return PurchaseCreation(
        line_id=line.id, transaction_id=envelope.id, reviewed_line=as_shown(line),
    )


def _press(seed_user, add, *matches):
    """Apply *matches* and then *add*, in one press, exactly as submitted."""
    return apply_reviewed(
        ReviewedBatch(
            consent=Consent.TICKED, matches=matches, creations=(add,),
            incomes=(), transfers=(), skips=(),
        ),
        a_scope(seed_user),
    )


class TestTheBillAMatchPaidIsNoLongerAPlan:
    """A bill for `$50.00`, a `$50.00` charge that is it, and a `$54.12` charge that is not."""

    @staticmethod
    def _staged(seed_user):
        """Return ``(bill, the line that is it, the ADD of the other charge)``."""
        statement = an_import(seed_user)
        pets = an_envelope(seed_user, name="Pets")
        bill = a_transaction(seed_user, name=_SHOP, amount="50.00")
        day = seed_user["bootstrap_period"].start_date
        paid_by = a_bank_line(
            seed_user, statement, amount="-50.00", merchant="Shell", posted_on=day,
        )
        other = a_bank_line(
            seed_user, statement, amount="-54.12", merchant=_SHOP, posted_on=day,
            sequence_in_group=1,
        )
        return bill, paid_by, _add_into(other, pets)

    def test_the_other_charge_is_added_once_the_bill_is_matched(self, seed_user):
        """One press matches the bill and adds the other charge: both land."""
        bill, paid_by, add = self._staged(seed_user)
        match = a_submission(a_scope(seed_user), line=paid_by, transactions=[bill])

        outcome = _press(seed_user, add, match)

        assert outcome.refused == EMPTY_TUPLE
        assert [item.line_ids for item in outcome.applied] == [
            (paid_by.id,), (add.line_id,),
        ]

    def test_and_is_refused_while_the_bill_is_unpaid(self, seed_user):
        """The control: with no match, the unpaid bill could be this charge."""
        _bill, _paid_by, add = self._staged(seed_user)

        outcome = _press(seed_user, add)

        assert outcome.applied == EMPTY_TUPLE
        [refused] = outcome.refused
        assert "it could be the $50.00 item you already have" in refused.reason


class TestAnEnvelopeIsWorthWhatWasCarriedIntoItNow:
    """`$100.00` a paycheck, and one press corrects what the last paycheck spent.

    It spent `$40.00`, so `$60.00` is carried in and the envelope is worth `$160.00`.
    The bank says the `$40.00` was `$45.00`: `$55.00` is carried, and it is worth
    `$155.00`.
    """

    @staticmethod
    def _staged(seed_user, charge):
        """Return ``(the match correcting $40.00 to $45.00, the ADD of a *charge*)``."""
        start = seed_user["bootstrap_period"]
        later = a_later_period(seed_user)
        spent_from = a_transaction(
            seed_user, name="Groceries", amount="100.00", is_envelope=True,
            template=True,
        )
        bought = a_purchase(
            seed_user, spent_from, amount="40.00", description="weekly shop",
            purchased_on=start.start_date,
        )
        carried_into = generate_row_of(spent_from.template, later)
        pets = a_transaction(
            seed_user, name="Pets", amount="500.00", is_envelope=True, period=later,
        )
        db.session.commit()
        carry_forward_service.carry_forward_unpaid(
            start.id, later.id, seed_user["scenario"].id,
            balance_ctx=BalanceContext.build(seed_user["user"].id),
        )
        db.session.commit()
        statement = an_import(seed_user)
        corrects = a_bank_line(
            seed_user, statement, amount="-45.00", merchant="Aldi",
            posted_on=start.start_date,
        )
        charged = a_bank_line(
            seed_user, statement, amount=charge, merchant="Costco",
            posted_on=later.start_date,
        )
        scope = a_scope(seed_user)
        (offered,) = [
            row for row in scope.candidates.rows
            if row.transaction_id == carried_into.id
        ]
        assert offered.cash_amount == Decimal("-160.00"), "the plant: 100.00 + 60.00"
        return (
            a_submission(scope, line=corrects, entries=[bought], residual="-5.00"),
            _add_into(charged, pets),
        )

    @pytest.mark.parametrize("charge, suggested", [
        ("-155.00", True), ("-160.00", False),
    ])
    def test_the_add_is_checked_against_the_new_worth(self, seed_user, charge, suggested):
        """`$155.00` is the envelope's to the cent now, and `$160.00` no longer is."""
        match, add = self._staged(seed_user, charge)

        outcome = _press(seed_user, add, match)

        reasons = {item.line_ids: item.reason for item in outcome.refused}
        if suggested:
            assert list(reasons) == [(add.line_id,)]
            assert "now suggests this line is Groceries ($155.00)" in reasons[
                (add.line_id,)
            ]
        else:
            assert not reasons
            assert outcome.recorded_count == 1


def test_a_cards_payment_is_worth_what_the_card_owes_now(seed_user, seed_periods):
    """A payment of all the card owes is `$500.00`, then `$600.00` once it owes `$100.00` more.

    The payment on Jan 16 pays what is owed at the end of Jan 15: the `$500.00` of Jan 5,
    and then the `$100.00` of Jan 8 with it.  The pass read before the second charge keeps
    its figure and the one after it has the new one, held at the same day (a Decision on
    step#5219).
    """
    card = a_visa(seed_user)
    plan_charge(seed_user, card, seed_periods[0], "500.00", date(2026, 1, 5))
    payment = payment_due(payday_payoff(seed_user, card), date(2026, 1, 16)).id
    held_on = date(2026, 1, 1)
    before = ReviewScope.build(
        BalanceContext.build(seed_user["user"].id, as_of=held_on), seed_user["account"].id,
    )

    def worth(scope):
        """Return what *scope* offers the payment at, out of checking."""
        (offered,) = [row for row in scope.candidates.rows if row.transfer_id == payment]
        return offered.cash_amount

    assert worth(before) == Decimal("-500.00")

    plan_charge(seed_user, card, seed_periods[0], "100.00", date(2026, 1, 8))
    after = before.after_the_matches()

    assert (worth(before), worth(after)) == (Decimal("-500.00"), Decimal("-600.00"))
    assert after.ctx.as_of == held_on
