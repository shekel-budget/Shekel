"""Which record of a match takes what the others leave of the bank's figure (step#7250).

A bank line says what its records come to together, not what each was.  So a match says which
one is the line less the others: the one a difference landed on, whose amount is that already,
and the newest where nothing differed.
"""

from decimal import Decimal

import pytest

from app.services import money_writer
from app.services.money_writer import Joined

from tests._events import event_of, match_on, payment_of, shown, takes_the_rest
from tests._test_helpers import create_account_of_type, create_transfer
from tests.test_services.test_statement_match._builders import a_transaction

from ._helpers import _bills_on_one_line


def _refs(bills):
    """Each bill's payment, by its ref, in the bills' order."""
    return [payment_of(bill).ref for bill in bills]


class TestWhichOneItIs:
    """Every way a match is made names exactly one of its own records."""

    def test_the_only_record_of_a_line(self, app, db, seed_user):
        """One bill, one line: the line is the bill's whole amount."""
        bill = a_transaction(seed_user, name="Water", amount="25.00")
        match = shown(
            bill, Decimal("-25.00"), seed_user["bootstrap_period"].start_date,
        )
        (line_id,) = match.line_ids

        assert takes_the_rest(line_id) == payment_of(bill)

    def test_the_one_the_difference_landed_on(self, app, db, seed_user):
        """$300.05 for three $100.00 bills, the five cents on the FIRST: $100.05 is its own.

        The first, so the newest cannot pass for it.
        """
        line, bills = _bills_on_one_line(
            seed_user, "-300.05", 3, difference="-0.05", lands_on=0,
        )
        first, *others = _refs(bills)

        assert takes_the_rest(line.id).ref == first
        assert first < min(others)
        assert payment_of(bills[0]).amount == Decimal("100.05")

    def test_the_newest_where_nothing_differed(self, app, db, seed_user):
        """$300.00 for three $100.00 bills: whichever is named is $100.00 either way."""
        line, bills = _bills_on_one_line(seed_user, "-300.00", 3)

        assert takes_the_rest(line.id).ref == max(_refs(bills))

    def test_the_row_made_for_a_difference_nobody_took(self, app, db, seed_user):
        """The five cents become a row of their own, which is what the bills leave."""
        line, bills = _bills_on_one_line(seed_user, "-300.05", 3, difference="-0.05")
        made = match_on(line.id).event_refs - set(_refs(bills))

        assert {takes_the_rest(line.id).ref} == made

    def test_a_transfers_side(self, app, db, seed_user):
        """The paying account's line is the transfer's whole amount."""
        savings = create_account_of_type(
            seed_user, db.session, "Savings", "Savings", anchor_balance=Decimal("0.00"),
        )
        transfer = create_transfer(
            seed_user, seed_user["account"], savings, seed_user["bootstrap_period"],
            amount=Decimal("50.00"),
        )
        match = shown(
            transfer, Decimal("-50.00"), seed_user["bootstrap_period"].start_date,
            account=seed_user["account"],
        )

        (line_id,) = match.line_ids

        assert takes_the_rest(line_id) == event_of(transfer)


class TestAMatchAlwaysNamesItsOwnRecord:
    """No match is left naming a record it does not hold."""

    def test_the_newest_left_takes_it_when_it_goes(self, app, db, seed_user):
        """The first bill took the rest; out of the match, the newest of the other two does."""
        line, bills = _bills_on_one_line(
            seed_user, "-300.05", 3, difference="-0.05", lands_on=0,
        )
        first, *others = _refs(bills)

        money_writer.release((first,))
        db.session.commit()

        assert match_on(line.id).event_refs == set(others)
        assert takes_the_rest(line.id).ref == max(others)

    def test_one_that_did_not_take_it_leaves_it_where_it_was(self, app, db, seed_user):
        """The second bill goes, and the first still takes the rest."""
        line, bills = _bills_on_one_line(
            seed_user, "-300.05", 3, difference="-0.05", lands_on=0,
        )
        first, second, _third = _refs(bills)

        money_writer.release((second,))
        db.session.commit()

        assert takes_the_rest(line.id).ref == first

    def test_a_match_naming_another_record_is_never_begun(self):
        """The writer's own refusal, which says which records the match does name."""
        with pytest.raises(ValueError, match=r"Record 9 takes the rest .* \(7, 8\)"):
            money_writer.attach(
                Joined(
                    account_id=1, owner_id=1, line_ids=(3,), side_ids=(7, 8),
                    filed_at_import=False,
                ),
                rest_side_id=9,
            )
