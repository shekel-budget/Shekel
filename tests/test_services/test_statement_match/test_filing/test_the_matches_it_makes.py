"""An import makes the matches it is sure of, and then the store rules file what is left.

step#7760, and the Decisions on it.  Josh picked that every exact match makes itself at import
(ruling#7756).  Which suggestions are sure is ``test_certain.py``'s; here it is the door: what is
stored, in which order, what a refusal costs, and which lines it may touch.  The figures and the
stores are made up.
"""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatementSourceEnum, StatusEnum
from app.extensions import db
from app.services.balance_at import BalanceContext
from app.services.statement_match import (
    Consent,
    ReviewScope,
    ReviewedBatch,
    apply_reviewed,
    file_new_swipes,
    proposed_submission,
    review_set,
)
from tests._card_charges import Charge, place_charge, plan_charge
from tests._card_payments import payday_payoff, payment_due
from tests._card_terms import a_visa
from tests._cards import add_card
from tests._empty import EMPTY_LIST, EMPTY_TUPLE
from tests._events import (
    BankDay,
    HowKnown,
    all_events,
    event,
    event_of,
    events_of,
    match_on,
    matches,
    paid,
    unmatched,
)
from tests._filed_lines import an_envelope
from tests._ledger_rows import a_purchase
from tests._plans import a_plan, day_of, savings_of
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, a_rule, a_sighting, an_import
from tests._test_helpers import create_transfer, restate_account_opening

from ._helpers import _balance_on, _file, _story


@pytest.fixture(name="statement")
def _statement(seed_user):
    """The import the lines came in."""
    return an_import(seed_user)


@pytest.fixture(name="line")
def _line(seed_user, statement):
    """Stage one bank line of the import, on the paycheck's third day unless said."""
    staged = []

    def stage(merchant, amount, *, under=None, **more):
        more.setdefault("posted_on", day_of(seed_user, 2))
        staged.append(a_bank_line(
            seed_user, under or statement, amount=amount, merchant=merchant,
            sequence_in_group=len(staged),
            description=f"POINT OF SALE DEBIT ({merchant})", **more,
        ))
        return staged[-1]

    return stage


def _imported(seed_user, statement):
    """Run the import's door, and return what it came to once it is flushed."""
    filing = _file(seed_user, statement)
    db.session.flush()
    return filing


def _waiting(seed_user):
    """Return the lines the page still asks about: with a suggestion, and with none."""
    review = review_set(a_scope(seed_user))
    return (
        sorted(one.line.line_id for one in review.proposals),
        sorted(one.line_id for one in review.unmatched),
    )


def _a_purchase_written_down(seed_user):
    """$50.00 at Kroger, in Groceries, not seen by the bank yet."""
    a_purchase(
        seed_user, an_envelope(seed_user), amount="50.00", description="Kroger",
        purchased_on=day_of(seed_user, 1),
    )
    return "-50.00"


def _a_bill_to_pay(seed_user):
    """$180.00 for electricity, planned and not paid."""
    a_plan(seed_user, "Electricity", "180.00")
    return "-180.00"


def _a_bill_he_marked_paid(seed_user):
    """The same bill, which he said he paid on the day the bank took it."""
    paid(a_plan(seed_user, "Electricity", "180.00"), on=day_of(seed_user, 2))
    return "-180.00"


def _a_deposit_to_come(seed_user):
    """$75.00 due in, not received."""
    a_plan(seed_user, "Refund check", "75.00", is_income=True)
    return "75.00"


def _a_transfer_to_make(seed_user):
    """$150.00 to savings, planned and not made."""
    create_transfer(
        seed_user, seed_user["account"], savings_of(seed_user), seed_user["bootstrap_period"],
        amount=Decimal("150.00"),
    )
    return "-150.00"


def _stored(seed_user, line):
    """Return the money and the match as they stand, without the ids each way gives anew."""
    match = match_on(line.id)
    return (
        [replace(one, record=None) for one in all_events()],
        len(match.event_refs), match.transfer_ids,
        [_balance_on(seed_user, day_of(seed_user, after)) for after in (0, 2, 13)],
    )


@pytest.mark.parametrize("item", [
    _a_purchase_written_down, _a_bill_to_pay, _a_bill_he_marked_paid, _a_deposit_to_come,
    _a_transfer_to_make,
])
def test_it_stores_what_a_yes_stores(seed_user, statement, line, item):
    """The import's, taken back, and then his own Yes: only who agreed to it differs."""
    one = line("Somewhere", item(seed_user))
    db.session.commit()

    tried = db.session.begin_nested()
    filing = _imported(seed_user, statement)
    by_the_import = _stored(seed_user, one)
    assert match_on(one.id).filed_at_import is True
    tried.rollback()
    db.session.expire_all()
    assert matches() == EMPTY_TUPLE, "taken back"

    scope = a_scope(seed_user)
    review = review_set(scope)
    pressed = apply_reviewed(
        ReviewedBatch(
            matches=(proposed_submission(review.card_subject(one.id)),),
            creations=(), incomes=(), transfers=(), skips=(), consent=Consent.TICKED,
        ),
        scope,
    )
    db.session.flush()

    assert _stored(seed_user, one) == by_the_import
    assert match_on(one.id).filed_at_import is False
    assert filing.matched == pressed


class TestWhatItCameTo:
    """The money, and what the import says it did."""

    def test_a_bill_is_marked_paid_on_the_banks_day(self, seed_user, statement, line):
        """$180.00 planned, and the bank took $180.00 on the paycheck's third day."""
        bill = a_plan(seed_user, "Electricity", "180.00")
        one = line("Duke Energy", "-180.00")
        before = _balance_on(seed_user, day_of(seed_user, 1))

        filing = _imported(seed_user, statement)

        [payment] = events_of(bill)
        assert bill.status_id == ref_cache.status_id(StatusEnum.DONE)
        assert payment.amount == Decimal("180.00")
        assert payment.side.bank_day == BankDay(day_of(seed_user, 2), HowKnown.BANK)
        assert match_on(one.id).event_refs == frozenset({payment.ref})
        assert _balance_on(seed_user, day_of(seed_user, 2)) == before - Decimal("180.00")
        assert filing.matched.applied_count == 1
        assert filing.matched_total == Decimal("-180.00")
        assert _story(filing) == {"filed": 0, "withheld": [], "refused": []}

    def test_a_transfer_is_marked_paid(self, seed_user, statement, line):
        """$150.00 leaves checking for savings on the bank's day."""
        savings = savings_of(seed_user)
        transfer = create_transfer(
            seed_user, seed_user["account"], savings, seed_user["bootstrap_period"],
            amount=Decimal("150.00"),
        )
        one = line("To savings", "-150.00")

        _imported(seed_user, statement)

        assert transfer.status_id == ref_cache.status_id(StatusEnum.DONE)
        assert event_of(transfer).amount == Decimal("150.00")
        assert match_on(one.id).transfer_ids == frozenset({transfer.id})

    def test_an_account_with_no_rule_and_no_cash_back(self, seed_user, statement, line):
        """A rule is no part of it: the store has none, and neither does any other."""
        a_plan(seed_user, "Electricity", "180.00")
        one = line("Duke Energy", "-180.00")

        assert _imported(seed_user, statement).says_nothing is False
        assert match_on(one.id) is not None

    def test_an_amount_he_typed_is_left_for_his_yes(self, seed_user, statement, line):
        """$50.00 written down and $50.13 at the bank: ruling#7756's own limit."""
        bought = a_purchase(
            seed_user, an_envelope(seed_user), amount="50.00", description="Kroger",
        )
        one = line("Kroger", "-50.13")

        filing = _imported(seed_user, statement)

        assert filing.says_nothing is True
        assert matches() == EMPTY_TUPLE
        assert event(bought.ref).amount == Decimal("50.00")
        assert _waiting(seed_user) == ([one.id], EMPTY_LIST)


class TestTheRulesFileWhatIsLeft:
    """The matches come first, and the books are read again after them."""

    def test_each_is_counted_apart(self, seed_user, statement, line):
        """A $180.00 bill is matched, and Food Lion's rule files $10.89: $190.89 in all."""
        groceries = an_envelope(seed_user)
        a_rule(seed_user, "Food Lion", template_id=groceries.template_id)
        a_plan(seed_user, "Electricity", "180.00")
        power = line("Duke Energy", "-180.00")
        food = line("Food Lion", "-10.89")

        filing = _imported(seed_user, statement)

        assert [one.line_ids for one in filing.matched.applied] == [(power.id,)]
        assert filing.matched_total == Decimal("-180.00")
        assert [one.line_ids for one in filing.outcome.applied] == [(food.id,)]
        assert (filing.filed_count, filing.filed_total, filing.rules_total) == (
            1, Decimal("-10.89"), Decimal("-10.89"),
        )
        assert [one.amount for one in events_of(groceries)] == [Decimal("10.89")]

    def test_one_shop_he_wrote_down_and_one_he_did_not(self, seed_user, statement, line):
        """Both at Food Lion, $50.00 and $54.12: one matched and one filed, $104.12 in all."""
        groceries = an_envelope(seed_user)
        a_rule(seed_user, "Food Lion", template_id=groceries.template_id)
        a_purchase(seed_user, groceries, amount="50.00", description="Food Lion")
        lines = [line("Food Lion", "-50.00"), line("Food Lion", "-54.12")]

        filing = _imported(seed_user, statement)

        assert filing.matched.applied_count == 1
        assert _story(filing) == {"filed": 1, "withheld": [], "refused": []}
        assert sorted(one.amount for one in events_of(groceries)) == [
            Decimal("50.00"), Decimal("54.12"),
        ]
        assert all(match_on(one.id).filed_at_import for one in lines)

    def test_a_bill_just_paid_holds_nothing_back(self, seed_user, statement, line):
        """The store's $50.00 bill is matched, so its $54.12 charge cannot be that bill.

        Judged by the offers as they stood before the match, the bill is still to pay, and the
        charge waits to be told apart from it.
        """
        groceries = an_envelope(seed_user)
        a_rule(seed_user, "Food Lion", template_id=groceries.template_id)
        bill = a_plan(seed_user, "Food Lion", "50.00")
        line("Food Lion", "-50.00")
        line("Food Lion", "-54.12")

        filing = _imported(seed_user, statement)

        assert bill.status_id == ref_cache.status_id(StatusEnum.DONE)
        assert _story(filing) == {"filed": 1, "withheld": [], "refused": []}
        assert [one.amount for one in events_of(groceries)] == [Decimal("54.12")]

    def test_a_payment_is_held_against_cash_back_at_what_it_is_worth_now(
        self, seed_user, seed_periods,
    ):
        """The card's payment of Jan 16 pays what is owed the day before.

        That is the $20.00 of Jan 5.  The $10.00 charge planned for Jan 20 is matched to a line
        of Jan 8, so it is owed by then too and the payment is $30.00, which is exactly the cash
        back the same file brings.  Cash back at the amount of a payment still to come is asked
        about and never filed.
        """
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "20.00", date(2026, 1, 5))
        place_charge(
            seed_user, card, seed_periods[1], Charge("Streaming", "10.00", date(2026, 1, 20)),
        )
        payment_due(payday_payoff(seed_user, card), date(2026, 1, 16))
        on_the_card = an_import(
            seed_user, card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
        )
        streaming = a_bank_line(
            seed_user, on_the_card, amount="-10.00", merchant="Streaming",
            posted_on=date(2026, 1, 8),
        )
        a_bank_line(
            seed_user, on_the_card, amount="30.00", merchant="CASH BACK",
            description="CASH BACK", posted_on=date(2026, 1, 14), sequence_in_group=1,
        )
        scope = ReviewScope.build(
            BalanceContext.build(seed_user["user"].id, as_of=date(2026, 1, 1)), card.id,
        )

        filing = file_new_swipes(scope, on_the_card.id)

        assert [one.line_ids for one in filing.matched.applied] == [(streaming.id,)]
        [held] = filing.withheld
        assert "your records already hold $30.00 arriving" in held.reason
        assert filing.filed_count == 0


class TestWhichLinesItMayTouch:
    """Only the ones this import is the first to show (ruling#7981)."""

    def test_a_line_of_an_earlier_import_waits(self, seed_user, statement, line):
        """It waited before, and the new file shows it again: still his to answer."""
        a_plan(seed_user, "Electricity", "180.00")
        a_plan(seed_user, "Water", "45.00")
        earlier = an_import(seed_user)
        power = line("Duke Energy", "-180.00", under=earlier)
        newer = an_import(seed_user)
        a_sighting(seed_user, newer, power)
        water = line("City", "-45.00", under=newer)

        filing = _imported(seed_user, newer)

        assert statement.id != newer.id
        assert [one.line_ids for one in filing.matched.applied] == [(water.id,)]
        assert _waiting(seed_user) == ([power.id], EMPTY_LIST)

    def test_one_he_undid_is_not_made_again(self, seed_user, statement, line):
        """Undo leaves the bill unpaid, and the next import of the same days leaves it so."""
        bill = a_plan(seed_user, "Electricity", "180.00")
        one = line("Duke Energy", "-180.00")
        before = _balance_on(seed_user, day_of(seed_user, 13))
        _imported(seed_user, statement)

        unmatched(match_on(one.id))

        assert bill.status_id == ref_cache.status_id(StatusEnum.PROJECTED)
        assert all_events() == EMPTY_TUPLE
        assert _balance_on(seed_user, day_of(seed_user, 13)) == before

        again = an_import(seed_user)
        a_sighting(seed_user, again, one)

        assert _imported(seed_user, again).says_nothing is True
        assert matches() == EMPTY_TUPLE
        assert _waiting(seed_user) == ([one.id], EMPTY_LIST)


@pytest.mark.parametrize("beside_it", [True, False])
def test_a_match_the_door_refuses_costs_its_own_line_alone(
    seed_user, statement, line, beside_it,
):
    """$250.00 left for a card on a day before that card's books open.

    The card's first balance already holds it, so the door refuses the payment.  A $180.00
    bill beside it is matched all the same, and the refusal is told with it or without.
    """
    card = add_card(seed_user)
    restate_account_opening(db.session, card, day_of(seed_user, 2) + timedelta(days=2))
    payment = create_transfer(
        seed_user, seed_user["account"], card, seed_user["bootstrap_period"],
        amount=Decimal("250.00"),
    )
    to_the_card = line("Visa", "-250.00")
    others = []
    if beside_it:
        a_plan(seed_user, "Electricity", "180.00")
        others.append(line("Duke Energy", "-180.00"))

    filing = _imported(seed_user, statement)

    assert [one.line_ids for one in filing.matched.applied] == [(one.id,) for one in others]
    [refused] = filing.matched.refused
    assert refused.line_ids == (to_the_card.id,)
    assert "Visa's books open on" in refused.reason
    assert filing.says_nothing is False
    assert payment.status_id == ref_cache.status_id(StatusEnum.PROJECTED)
    assert events_of(payment) == EMPTY_TUPLE
    assert _waiting(seed_user) == ([to_the_card.id], EMPTY_LIST)
