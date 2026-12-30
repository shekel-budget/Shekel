"""What a key or a CHECK of the three tables refuses, each asked of records the app made."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DataError, IntegrityError

from app.extensions import db

from ._world import refused, write

_EVENT = "UPDATE budget.financial_events SET {} WHERE id = :{}"
_SIDE = "UPDATE budget.financial_event_sides SET {} WHERE id = :{}"
_SHARE = "UPDATE budget.financial_event_shares SET {} WHERE id = :{}"


def _one(statement, world, name):
    """Return the one row *statement* reads of what *world* calls *name*."""
    return tuple(db.session.execute(text(statement), {"id": world[name]}).one())


class TestAnEvent:
    """``budget.financial_events``: one real thing that happened, whose it is and what it is."""

    @pytest.mark.parametrize("rule, statement", [
        pytest.param(
            "ck_financial_events_version_id_positive",
            _EVENT.format("version_id = 0", "purchase_event"), id="version nothing",
        ),
        pytest.param(
            "ck_financial_events_transfer_has_its_plans_name",
            _EVENT.format("description = NULL", "purchase_event"), id="a purchase with no name",
        ),
        pytest.param(
            "ck_financial_events_transfer_has_its_plans_name",
            _EVENT.format("description = 'Rainy day'", "sent_event"),
            id="a transfer with a name of its own",
        ),
        pytest.param(
            "fk_financial_events_transfer",
            "INSERT INTO budget.financial_events (owner_id, recorded_by_id, transfer_id) "
            "VALUES (:stranger, :stranger, :waiting)", id="another owner's transfer",
        ),
        pytest.param(
            "uq_financial_events_transfer",
            "INSERT INTO budget.financial_events (owner_id, recorded_by_id, transfer_id) "
            "VALUES (:owner, :owner, :sent)", id="one transfer twice",
        ),
        pytest.param(
            "fk_financial_events_recorded_by",
            _EVENT.format("recorded_by_id = 0", "purchase_event"), id="recorded by nobody",
        ),
        pytest.param(
            "fk_financial_events_transfer_not_deleted",
            "UPDATE budget.transfers SET is_deleted = TRUE WHERE id = :sent",
            id="a deleted transfer still holding its money",
        ),
    ])
    def test_it_refuses(self, world, rule, statement):
        """Each bad event, by the rule that names it."""
        refused(world, rule, statement)

    @pytest.mark.parametrize("rule, gone", [
        ("fk_financial_events_first_side", "purchase_side"),
        ("fk_financial_events_first_side", "sent_side"),
        ("fk_financial_events_second_side", "sent_to_side"),
    ])
    def test_it_holds_every_side_its_kind_has(self, world, rule, gone):
        """A purchase through no account, and half a Paid transfer, from either end."""
        refused(world, rule, f"DELETE FROM budget.financial_event_sides WHERE id = :{gone}")

    @pytest.mark.parametrize("letters, stored", [(200, True), (201, False)])
    def test_its_name_holds_two_hundred_letters(self, world, letters, stored):
        """The longest a form takes, and one letter more."""
        world["name"] = "M" * letters
        named = _EVENT.format("description = :name", "purchase_event")
        if stored:
            write(world, named)
            return
        with pytest.raises(DataError, match="character varying\\(200\\)"):
            write(world, named)
        db.session.rollback()

    def test_its_delete_takes_its_sides_and_shares(self, world):
        """CONTROL: the whole event goes in one statement, and leaves nothing of itself."""
        write(world, "DELETE FROM budget.financial_events WHERE id = :sent_event")

        for table in ("financial_event_sides", "financial_event_shares"):
            assert _one(
                f"SELECT count(*) FROM budget.{table} WHERE event_id = :id", world, "sent_event",
            ) == (0,)

    def test_a_transfer_emptied_of_its_money_is_hidden_in_the_same_save(self, world):
        """CONTROL: the rule on a deleted transfer waits for the end of the save."""
        write(
            world, "UPDATE budget.transfers SET is_deleted = TRUE WHERE id = :sent",
            "DELETE FROM budget.financial_events WHERE id = :sent_event",
        )

        assert _one(
            "SELECT is_deleted FROM budget.transfers WHERE id = :id", world, "sent",
        ) == (True,)


class TestASide:
    """``budget.financial_event_sides``: one account, and what is known of the money there."""

    @pytest.mark.parametrize("rule, statement", [
        pytest.param(
            "uq_financial_event_sides_event_end",
            "INSERT INTO budget.financial_event_sides (event_id, owner_id, account_id) "
            "VALUES (:purchase_event, :owner, :second)", id="a purchase through two accounts",
        ),
        pytest.param(
            "ck_financial_event_sides_one_end",
            _SIDE.format("to_transfer_id = from_transfer_id", "sent_side"),
            id="both ends of a transfer",
        ),
        pytest.param(
            "ck_financial_event_sides_after_balance_not_in",
            _SIDE.format("in_balance_id = :typed, after_balance_id = :typed", "sent_side"),
            id="in a balance and not in it",
        ),
        pytest.param(
            "ck_financial_event_sides_after_balance_of_a_transfer",
            _SIDE.format("after_balance_id = :typed", "purchase_side"),
            id="a purchase not in a balance",
        ),
        pytest.param(
            "fk_financial_event_sides_event",
            _SIDE.format("owner_id = :stranger, account_id = :theirs", "purchase_side"),
            id="another owner's side",
        ),
        pytest.param(
            "fk_financial_event_sides_event_kind",
            _SIDE.format("from_transfer_id = NULL", "sent_side"),
            id="a transfer's side naming no transfer",
        ),
        pytest.param(
            "fk_financial_event_sides_event_transfer",
            _SIDE.format("from_transfer_id = :other", "sent_side"),
            id="a side moved to another transfer",
        ),
        pytest.param(
            "fk_financial_event_sides_account",
            _SIDE.format("account_id = :theirs", "purchase_side"), id="another owner's account",
        ),
        pytest.param(
            "fk_financial_event_sides_from",
            _SIDE.format("account_id = :second", "sent_side"),
            id="left an account its transfer does not name",
        ),
        pytest.param(
            "fk_financial_event_sides_to",
            _SIDE.format("account_id = :second", "sent_to_side"),
            id="reached an account its transfer does not name",
        ),
        pytest.param(
            "fk_financial_event_sides_match",
            _SIDE.format("match_id = :match", "sent_to_side"),
            id="shown by another account's line",
        ),
        pytest.param(
            "fk_financial_event_sides_in_balance",
            _SIDE.format("in_balance_id = :typed_for_savings", "purchase_side"),
            id="in another account's balance",
        ),
        pytest.param(
            "fk_financial_event_sides_after_balance",
            _SIDE.format("after_balance_id = :typed_for_savings", "sent_side"),
            id="not in another account's balance",
        ),
    ])
    def test_it_refuses(self, world, rule, statement):
        """Each bad side, by the rule that names it."""
        refused(world, rule, statement)

    def test_an_account_money_moved_through_is_not_deleted(self, world):
        """A purchase on it alone is enough: no plan, no transfer and no line is there."""
        write(world, _SIDE.format("account_id = :second", "purchase_side"))

        refused(
            world, "fk_financial_event_sides_account",
            "DELETE FROM budget.accounts WHERE id = :second",
        )

    def test_a_transfer_moved_to_another_account_takes_its_side_there(self, world):
        """CONTROL: one statement on the transfer, and both sides still stand on its accounts."""
        write(world, "UPDATE budget.transfers SET from_account_id = :second WHERE id = :sent")

        accounts = "SELECT account_id FROM budget.financial_event_sides WHERE id = :id"
        assert _one(accounts, world, "sent_side") == (world["second"],)
        assert _one(accounts, world, "sent_to_side") == (world["savings"],)

    def test_what_is_said_of_its_own_account_stands(self, world):
        """CONTROL: in its account's balance, or not in it, on the day its owner gave."""
        write(
            world, _SIDE.format("after_balance_id = :typed", "sent_side"),
            _SIDE.format("in_balance_id = :typed_for_savings", "sent_to_side"),
            _SIDE.format("stated_bank_day = :day_2", "purchase_side"),
        )


class TestAShare:
    """``budget.financial_event_shares``: how much of an event was for which plan."""

    @pytest.mark.parametrize("rule, statement", [
        pytest.param(
            "ck_financial_event_shares_one_amount",
            _SHARE.format("amount = NULL", "purchase_share"), id="no amount",
        ),
        pytest.param(
            "ck_financial_event_shares_one_amount",
            _SHARE.format("amount_from_match_id = :match", "purchase_share"),
            id="an amount and a line's",
        ),
        pytest.param(
            "ck_financial_event_shares_amount_real_nonzero",
            _SHARE.format("amount = 0", "purchase_share"), id="nothing",
        ),
        pytest.param(
            "ck_financial_event_shares_amount_real_nonzero",
            _SHARE.format("amount = 'NaN'", "purchase_share"), id="not a number",
        ),
        pytest.param(
            "ck_financial_event_shares_transfer_amount_positive",
            _SHARE.format("amount = -5", "sent_share"), id="a transfer going backwards",
        ),
        pytest.param(
            "fk_financial_event_shares_event",
            _SHARE.format("owner_id = :stranger, transaction_id = :their_plan", "purchase_share"),
            id="another owner's share",
        ),
        pytest.param(
            "fk_financial_event_shares_event_kind",
            _SHARE.format("transaction_id = :groceries", "sent_share"),
            id="a transfer for an envelope",
        ),
        pytest.param(
            "fk_financial_event_shares_event_kind",
            _SHARE.format("transaction_id = NULL", "payment_share"), id="a payment for no plan",
        ),
        pytest.param(
            "ck_financial_event_shares_transfer_is_no_purchase",
            _SHARE.format("transaction_id = NULL", "purchase_share"), id="a purchase for no plan",
        ),
        pytest.param(
            "ck_financial_event_shares_transfer_is_no_purchase",
            _SHARE.format("is_purchase = TRUE", "sent_share"), id="a transfer that was bought",
        ),
        pytest.param(
            "fk_financial_event_shares_plan",
            _SHARE.format("transaction_id = :their_plan", "purchase_share"),
            id="another owner's plan",
        ),
        pytest.param(
            "uq_financial_event_shares_event_plan",
            "INSERT INTO budget.financial_event_shares "
            "(event_id, owner_id, transaction_id, amount, is_purchase) "
            "VALUES (:purchase_event, :owner, :groceries, 5, TRUE)", id="one plan twice",
        ),
        pytest.param(
            "uq_financial_event_shares_one_of_a_transfer",
            "INSERT INTO budget.financial_event_shares "
            "(event_id, owner_id, amount, is_purchase) "
            "VALUES (:sent_event, :owner, 5, FALSE)", id="a transfer's money in two",
        ),
        pytest.param(
            "fk_financial_event_shares_amount_from_match",
            _SHARE.format("amount = NULL, amount_from_match_id = :match", "purchase_share"),
            id="the amount of a line that is other money",
        ),
    ])
    def test_it_refuses(self, world, rule, statement):
        """Each bad share, by the rule that names it."""
        refused(world, rule, statement)

    def test_each_says_whether_it_was_bought(self, world):
        """With no answer it is refused: nothing else says it, and no default guesses."""
        with pytest.raises(IntegrityError, match='null value in column "is_purchase"'):
            write(
                world,
                "INSERT INTO budget.financial_event_shares "
                "(event_id, owner_id, transaction_id, amount) "
                "VALUES (:purchase_event, :owner, :dining, 5)",
            )
        db.session.rollback()

    @pytest.mark.parametrize("amount", ["-25.00", "0.01", "9999999999.99"])
    def test_an_amount_a_purchase_may_be(self, world, amount):
        """CONTROL: a refund (ruling bank_import:R-II), a cent, and the most the column holds."""
        write(world, _SHARE.format(f"amount = {amount}", "purchase_share"))

    def test_a_purchase_may_be_for_two_plans(self, world):
        """CONTROL: $25.00 of one receipt for Groceries and $5.00 for Dining out."""
        write(
            world,
            "INSERT INTO budget.financial_event_shares "
            "(event_id, owner_id, transaction_id, amount, is_purchase) "
            "VALUES (:purchase_event, :owner, :dining, 5, TRUE)",
        )


class TestADeletedPlanHoldsNoMoney:
    """``fk_financial_event_shares_plan_not_deleted``, whichever of the two arrives second.

    A deleted plan is on no screen, so money left under it is counted by a balance and shown
    nowhere (rulings R-CC89, R-CC92).
    """

    _RULE = "fk_financial_event_shares_plan_not_deleted"
    _HIDE = "UPDATE budget.transactions SET is_deleted = TRUE WHERE id = :{}"

    @pytest.mark.parametrize("plan", ["groceries", "rent"])
    def test_a_plan_holding_money_is_not_hidden(self, world, plan):
        """An envelope with its purchases, and a bill with its payment."""
        refused(world, self._RULE, self._HIDE.format(plan))

    def test_no_money_is_put_under_a_hidden_one(self, world):
        """A purchase moved onto it is refused as one recorded there is."""
        write(world, self._HIDE.format("dining"))

        refused(world, self._RULE, _SHARE.format("transaction_id = :dining", "purchase_share"))
        refused(
            world, self._RULE,
            "INSERT INTO budget.financial_event_shares "
            "(event_id, owner_id, transaction_id, amount, is_purchase) "
            "VALUES (:purchase_event, :owner, :dining, 5, TRUE)",
        )

    def test_its_money_taken_off_and_the_plan_hidden_in_one_save(self, world):
        """CONTROL: which of the two is written first is no matter.

        The Rent is planned again in the same save, since a paid plan holds a payment whether or
        not anybody can see it (step#6239).
        """
        write(
            world, self._HIDE.format("rent"),
            "DELETE FROM budget.financial_events WHERE id = :payment_event",
            "UPDATE budget.transactions SET status_id = :projected WHERE id = :rent",
        )
