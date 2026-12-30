"""The six rules that read several rows at once (:mod:`app.event_infrastructure`)."""

from decimal import Decimal

import pytest
from sqlalchemy import text

from app.extensions import db
from app.models.account import Account
from app.models.statement_match import StatementMatch
from app.models.transfer import Transfer
from tests._events import shown

from ._world import refused, write

_EVENT = "UPDATE budget.financial_events SET {} WHERE id = :{}"
_SIDE = "UPDATE budget.financial_event_sides SET {} WHERE id = :{}"


class TestMoneyThatMovedIsForSomePlan:
    """``ck_financial_events_has_a_share``."""

    @pytest.mark.parametrize("share", ["purchase_share", "payment_share", "sent_share"])
    def test_its_last_share_does_not_go_alone(self, world, share):
        """A purchase, a payment and a transfer, each left saying what it was and not how much."""
        refused(
            world, "ck_financial_events_has_a_share",
            f"DELETE FROM budget.financial_event_shares WHERE id = :{share}",
        )

    def test_nor_moves_to_another_event(self, world):
        """The Rent's $120.00 made part of the Kroger purchase leaves the Rent's event empty."""
        refused(
            world, "ck_financial_events_has_a_share",
            "UPDATE budget.financial_event_shares SET event_id = :purchase_event "
            "WHERE id = :payment_share",
        )


class TestMoneyThatMovedHasADay:
    """``ck_financial_events_knows_a_day``."""

    _RULE = "ck_financial_events_knows_a_day"

    @pytest.mark.parametrize("event", ["purchase_event", "sent_event"])
    def test_nobody_said_one_and_nothing_gives_one(self, world, event):
        """The day it happened taken off a purchase and a transfer no bank has shown."""
        refused(world, self._RULE, _EVENT.format("occurred_on = NULL", event))

    @pytest.mark.parametrize("says, unsays", [
        ("stated_bank_day = :day_3", "stated_bank_day = NULL"),
        ("in_balance_id = :typed", "in_balance_id = NULL"),
    ])
    def test_what_gives_it_one_is_enough_until_it_goes(self, world, says, unsays):
        """CONTROL, then the refusal: the bank day he gave, or the typed balance that had it."""
        write(
            world, _SIDE.format(says, "sent_side"),
            _EVENT.format("occurred_on = NULL", "sent_event"),
        )

        refused(world, self._RULE, _SIDE.format(unsays, "sent_side"))

    def test_a_bank_lines_day_is_enough_until_its_match_ends(self, world):
        """CONTROL, then the refusal: the $10.00 purchase the bank showed on day 3."""
        write(world, _EVENT.format("occurred_on = NULL", "shown_event"))

        refused(
            world, self._RULE,
            _SIDE.format("match_id = NULL", "shown_side"),
            "DELETE FROM budget.statement_matches WHERE id = :match",
        )


class TestATransferHoldingMoneyIsPaid:
    """``ck_financial_events_transfer_is_paid``, whichever of the two arrives second."""

    _RULE = "ck_financial_events_transfer_is_paid"
    _MARK = "UPDATE budget.transfers SET status_id = :{} WHERE id = :sent"

    @pytest.mark.parametrize("status", ["projected", "cancelled"])
    def test_one_still_holding_it_does_not_leave_paid(self, world, status):
        """Planned again it would count twice; cancelled, it says no money moved."""
        refused(world, self._RULE, self._MARK.format(status))

    def test_none_is_recorded_on_one_that_waits(self, world):
        """The whole event, both sides and its amount, under a transfer not marked Paid."""
        refused(world, self._RULE, """
            WITH made AS (
                INSERT INTO budget.financial_events
                       (owner_id, recorded_by_id, transfer_id, occurred_on)
                VALUES (:owner, :owner, :waiting, :day_4) RETURNING id
            ), sides AS (
                INSERT INTO budget.financial_event_sides
                       (event_id, owner_id, account_id, from_transfer_id, to_transfer_id)
                SELECT id, :owner, side.account, side.leaves, side.reaches
                  FROM made, (VALUES (CAST(:checking AS INTEGER), CAST(:waiting AS INTEGER),
                                      CAST(NULL AS INTEGER)),
                                     (:savings, NULL, :waiting))
                             AS side (account, leaves, reaches)
            )
            INSERT INTO budget.financial_event_shares (event_id, owner_id, amount, is_purchase)
            SELECT id, :owner, 70, FALSE FROM made
        """)

    def test_its_money_taken_off_and_the_transfer_planned_again_in_one_save(self, world):
        """CONTROL: an Undo, whichever of the two is written first."""
        write(
            world, self._MARK.format("projected"),
            "DELETE FROM budget.financial_events WHERE id = :sent_event",
        )

    def test_nothing_holds_a_plan_row_to_it(self, world):
        """CONTROL: an open plan can hold money, and what remains of it is counted less."""
        write(world, "UPDATE budget.transactions SET status_id = :projected WHERE id = :rent")


class TestMoneyIsSpentByTheDayItLeft:
    """``ck_financial_events_spent_by_its_stated_day``: what his own two days may say."""

    _RULE = "ck_financial_events_spent_by_its_stated_day"

    @pytest.mark.parametrize("statement", [
        pytest.param(_SIDE.format("stated_bank_day = :day_1", "purchase_side"), id="a bank day"),
        pytest.param(_SIDE.format("in_balance_id = :typed", "purchase_side"), id="a tick"),
    ])
    def test_a_purchase_did_not_leave_before_it_was_made(self, world, statement):
        """Made on day 2: the bank took it on day 1, or the balance typed for day 1 had it."""
        refused(world, self._RULE, statement)

    def test_nor_is_it_made_later_than_it_left(self, world):
        """The other of the two days moved: the bank took it on day 3, made on day 4."""
        write(world, _SIDE.format("stated_bank_day = :day_3", "purchase_side"))

        refused(world, self._RULE, _EVENT.format("occurred_on = :day_4", "purchase_event"))

    def test_on_its_own_day_it_may(self, world):
        """CONTROL: bought and taken on day 2."""
        write(world, _SIDE.format("stated_bank_day = :day_2", "purchase_side"))

    def test_a_transfer_is_not_held_to_it(self, world):
        """CONTROL: Paid pressed on day 4, one bank's day known better: day 3."""
        write(world, _SIDE.format("stated_bank_day = :day_3", "sent_side"))

    def test_nor_is_a_bank_lines_day(self, world):
        """CONTROL: the line of day 3 stands though he says he bought it on day 4 (step#7254)."""
        write(world, _EVENT.format("occurred_on = :day_4", "shown_event"))


class TestTwoLinesOfOneTransferAgree:
    """``ck_financial_events_transfer_lines_agree``: it is one figure, and either line gives it."""

    _RULE = "ck_financial_events_transfer_lines_agree"
    _SAYS = "UPDATE budget.bank_statement_lines SET amount = {} WHERE id = :{}"

    @pytest.fixture(name="both_shown")
    def _both_shown(self, world):
        """The $300.00 transfer, shown by Checking's statement and then by Savings'."""
        sent = db.session.get(Transfer, world["sent"])
        for amount, account in ((Decimal("-300.00"), "checking"), (Decimal("300.00"), "savings")):
            shown(sent, amount, world["day_4"], account=db.session.get(Account, world[account]))
        db.session.commit()
        return world | {
            line: db.session.get(StatementMatch, side.match_id).bank_line_id
            for line, side in zip(("left", "reached"), sent.event.sides, strict=True)
        }

    def test_a_line_that_says_another_amount_is_refused(self, both_shown):
        """Savings' line says $299.00 of the $300.00 Checking's says left."""
        refused(both_shown, self._RULE, self._SAYS.format("299", "reached"))

    def test_both_say_the_new_amount_in_one_save(self, both_shown):
        """CONTROL: asked as the save ends, so two lines move together."""
        write(
            both_shown, self._SAYS.format("299", "reached"), self._SAYS.format("-299", "left"),
        )

    def test_one_shared_with_other_money_need_not(self, both_shown):
        """CONTROL, then the refusal: Checking's line is $325.00, the Kroger $25.00 in it too.

        The other money gone from that line, the transfer is all of it, and the two disagree.
        """
        write(
            both_shown, self._SAYS.format("-325", "left"),
            "UPDATE budget.financial_event_sides SET match_id = ("
            "SELECT id FROM budget.statement_matches WHERE bank_line_id = :left"
            ") WHERE id = :purchase_side",
        )

        refused(both_shown, self._RULE, _SIDE.format("match_id = NULL", "purchase_side"))


class TestAPaidPlanSaysHowItWasPaid:
    """``ck_transactions_paid_holds_a_payment``: a payment, or the day it was closed."""

    _RULE = "ck_transactions_paid_holds_a_payment"
    _MARK = "UPDATE budget.transactions SET status_id = :{} WHERE id = :{}"
    _TAKEN_OFF = "DELETE FROM budget.financial_events WHERE id = :payment_event"

    @pytest.mark.parametrize("plan", ["phone", "dining", "groceries"])
    def test_none_is_marked_paid_with_nothing_paid(self, world, plan):
        """A bill, an empty envelope, and one that holds purchases, which paid for nothing else."""
        refused(world, self._RULE, self._MARK.format("paid", plan))

    def test_nor_is_a_hidden_one(self, world):
        """One nobody can see is held to it too."""
        refused(
            world, self._RULE,
            "UPDATE budget.transactions SET status_id = :paid, is_deleted = TRUE "
            "WHERE id = :phone",
        )

    @pytest.mark.parametrize("change", [
        pytest.param(_TAKEN_OFF, id="taken off"),
        pytest.param(
            "UPDATE budget.financial_event_shares SET is_purchase = TRUE "
            "WHERE id = :payment_share", id="called a purchase",
        ),
        pytest.param(
            "UPDATE budget.financial_event_shares SET transaction_id = :phone "
            "WHERE id = :payment_share", id="given to another bill",
        ),
    ])
    def test_its_one_payment_does_not_go_alone(self, world, change):
        """The $120.00 Rent stays Paid with nothing left that paid it."""
        refused(world, self._RULE, change)

    def test_nor_does_the_day_it_was_closed(self, world):
        """CONTROL, then the refusal: the Phone closed on day 3 at nothing, and its day cleared."""
        write(
            world,
            "UPDATE budget.transactions SET status_id = :paid, closed_on = :day_3 "
            "WHERE id = :phone",
        )

        refused(
            world, self._RULE, "UPDATE budget.transactions SET closed_on = NULL WHERE id = :phone",
        )

    def test_the_payment_and_the_bill_go_back_in_one_save(self, world):
        """CONTROL: an Undo, the payment first and then the bill, or the other way about."""
        write(world, self._TAKEN_OFF, self._MARK.format("projected", "rent"))

    def test_one_of_two_payments_may_go(self, world):
        """CONTROL: the Phone's money moved onto the Rent, and the Rent's own taken off."""
        write(
            world,
            "UPDATE budget.financial_event_shares SET transaction_id = :rent, "
            "is_purchase = FALSE WHERE id = :purchase_share",
        )

        write(world, self._TAKEN_OFF)

    def test_a_transfer_is_not_held_to_it(self, world):
        """CONTROL: one closed at $0.00 says no day and holds nothing."""
        write(world, "UPDATE budget.transfers SET status_id = :paid WHERE id = :waiting")


def test_each_rule_is_asked_at_commit(world):
    """Every trigger of the module is there, once, and waits for the end of the save."""
    del world
    fired = db.session.execute(text(
        "SELECT t.tgrelid::regclass::text, t.tgname, t.tgdeferrable, t.tginitdeferred "
        "FROM pg_trigger t WHERE t.tgname LIKE 'ck_financial_event%' "
        "OR t.tgname = 'ck_transactions_paid_holds_a_payment' ORDER BY 1, 2"
    )).all()
    assert {tuple(row) for row in fired} == {
        (f"budget.{table}", trigger, True, True)
        for trigger, tables in (
            ("ck_financial_event_holds", (
                "financial_events", "financial_event_sides", "financial_event_shares",
                "transfers",
            )),
            ("ck_financial_event_transfer_lines_agree", (
                "statement_matches", "financial_event_sides", "bank_statement_lines",
            )),
            ("ck_transactions_paid_holds_a_payment", (
                "transactions", "financial_event_shares",
            )),
        )
        for table in tables
    }
