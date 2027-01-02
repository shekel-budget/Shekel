"""Every door that makes or moves a one-time expense says what it says of Unplanned (step#6129).

The rule is :mod:`app.services.one_time_answer`'s and is graded there, on named days.  Here
each door is driven and the row it leaves is read: the grid's two add forms, a bank line's
expense and its deposit, a card's own item, Carry Forward, and the paycheck picked on the
item's own form.

``seed_periods_today`` puts today in paycheck 4 of 10: 0 to 3 have ended, and 5 on have not
begun.
"""

from datetime import timedelta

import pytest

from app import ref_cache
from app.enums import CardItemKindEnum, OneTimeAnswerEnum, TxnTypeEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.services import statement_match
from app.services.card_item_row import item_row_for
from app.services.one_time_answer import (
    COMES_OUT,
    NOT_ASKED,
    OneTimeTerms,
    state_terms,
    terms_of,
)
from app.services.statement_match import IncomeCreation, PurchaseCreation
from tests._carried_envelopes import press_carry_forward, spend_on_payday
from tests._filed_lines import (
    a_purchase_in_a_minted_envelope,
    add_income,
    add_purchase,
)
from tests._held_clock import held_at
from tests._ledger_rows import a_transaction
from tests._match_submission import a_submission
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import (
    create_account_of_type,
    derived_span,
    generate_row_of,
    leftover_answer_for,
    make_expense_template,
)
from tests.test_routes._row_cards import placed_one_off, submit_row_card

_ON_TOP = OneTimeTerms(OneTimeAnswerEnum.ON_TOP)
_LEFT_OUT = OneTimeTerms(OneTimeAnswerEnum.LEFT_OUT)


def _out_of(period):
    """What an expense that moved on from ended *period* says."""
    return OneTimeTerms(OneTimeAnswerEnum.COMES_OUT, period.id)


def _says(row):
    """What *row* says, as it is stored."""
    db.session.expire_all()
    return terms_of(db.session.get(Transaction, row.id))


def _the_one_named(name):
    """The one row called *name*."""
    return db.session.query(Transaction).filter_by(name=name).one()


def _row_in(row, period):
    """The one row of *row*'s item in *period*."""
    return db.session.query(Transaction).filter_by(
        template_id=row.template_id, pay_period_id=period.id,
    ).one()


def _made_to_say(row, terms):
    """Store *terms* on *row*, as his pick on the item does, committed."""
    state_terms(row, terms)
    db.session.commit()
    return row


@pytest.mark.parametrize("door", ["/transactions/inline", "/transactions"])
@pytest.mark.parametrize("added", [
    pytest.param((2, TxnTypeEnum.EXPENSE, COMES_OUT), id="an ended paycheck"),
    pytest.param((4, TxnTypeEnum.EXPENSE, COMES_OUT), id="the running one"),
    pytest.param((5, TxnTypeEnum.EXPENSE, _ON_TOP), id="one not begun"),
    pytest.param((4, TxnTypeEnum.INCOME, NOT_ASKED), id="income"),
    pytest.param((5, TxnTypeEnum.INCOME, NOT_ASKED), id="income ahead"),
])
def test_added_by_hand(auth_client, seed_user, seed_periods_today, door, added):
    """The grid's quick create and its Add Transaction form, by the paycheck it is added to.

    An expense comes out of a begun paycheck's money and is on top of a later one's.
    """
    paycheck, kind, says = added
    answer = auth_client.post(door, data={
        "name": "Tire",
        "estimated_amount": "140.00",
        "account_id": seed_user["account"].id,
        "category_id": seed_user["categories"]["Groceries"].id,
        "pay_period_id": seed_periods_today[paycheck].id,
        "transaction_type_id": ref_cache.txn_type_id(kind),
        "leftover_answer_id": leftover_answer_for(),
        "scenario_id": seed_user["scenario"].id,
    })

    assert answer.status_code == 201, answer.data[:400]
    assert _says(_the_one_named("Tire")) == says


class TestMadeFromABankLine:
    """Money the bank has already moved: spending comes out, and money in is not asked."""

    def test_an_expense_made_for_it(self, seed_user):
        """A library fine filed under an expense of its own."""
        a_purchase_in_a_minted_envelope(seed_user)

        assert _says(_the_one_named("Public Library")) == COMES_OUT

    def test_a_shops_expense_in_another_paycheck(self, seed_user, seed_periods_today):
        """A shop's expense from paycheck 2 gets a row in paycheck 3 for a line there."""
        held = _made_to_say(placed_one_off(
            seed_user, seed_periods_today[2], name="Corner Market", is_envelope=True,
        ), _ON_TOP)
        line = a_bank_line(
            seed_user, an_import(seed_user), amount="-31.56",
            posted_on=seed_periods_today[3].start_date, merchant="Corner Market",
        )

        add_purchase(
            seed_user, PurchaseCreation(line_id=line.id, template_id=held.template_id),
        )

        assert _says(_row_in(held, seed_periods_today[3])) == COMES_OUT
        assert _says(held) == _ON_TOP

    def test_a_deposit(self, seed_user):
        """A dividend recorded as income."""
        line = a_bank_line(
            seed_user, an_import(seed_user), amount="0.15", merchant="Dividend Earned",
        )

        recorded = add_income(seed_user, IncomeCreation(line_id=line.id))

        row = db.session.get(Transaction, recorded.transaction_id)
        assert row.is_income is True
        assert _says(row) == NOT_ASKED

    def test_what_a_match_leaves_over(self, seed_user):
        """A -$57.96 line matched to $30.00 and $20.00 bills: the $7.96 is an expense too."""
        line = a_bank_line(
            seed_user, an_import(seed_user), amount="-57.96",
            posted_on=seed_user["bootstrap_period"].start_date,
        )
        bills = [
            a_transaction(seed_user, name="Water", amount="30.00"),
            a_transaction(seed_user, name="Gas", amount="20.00"),
        ]
        scope = a_scope(seed_user)

        statement_match.accept_match(a_submission(
            scope, line=line, transactions=bills, residual="-7.96",
        ), scope, filed_at_import=False)

        db.session.flush()
        (extra,) = db.session.query(Transaction).filter(
            Transaction.category_id.is_(None),
        )
        assert _says(extra) == COMES_OUT

    @pytest.mark.parametrize("kind", list(CardItemKindEnum))
    def test_a_cards_own_item(self, seed_user, seed_periods_today, kind):
        """Its cash back, interest and fees are no purchase of his."""
        card = create_account_of_type(seed_user, db.session, "Credit Card", "Visa")
        db.session.commit()

        placed = item_row_for(
            card, kind, derived_span(seed_periods_today[4]),
            scenario_id=seed_user["scenario"].id,
        )
        db.session.commit()

        assert placed.placed is True
        assert _says(placed.row) == NOT_ASKED


def test_a_repeating_items_row_says_nothing(seed_user, seed_periods_today):
    """Rent comes out of its own plan: generated, then carried forward unpaid."""
    rent = generate_row_of(
        make_expense_template(db.session, seed_user), seed_periods_today[3],
    )
    db.session.commit()
    assert _says(rent) == NOT_ASKED

    press_carry_forward(seed_user, seed_periods_today[3], seed_periods_today[4])

    assert _says(rent) == NOT_ASKED
    assert rent.pay_period_id == seed_periods_today[4].id


class TestCarriedForward:
    """Carry Forward's three ways to move a one-time expense out of an ended paycheck."""

    def test_an_unpaid_bill(self, seed_user, seed_periods_today):
        """A $200 repair unpaid at the end of paycheck 3 goes on coming out of it."""
        repair = placed_one_off(seed_user, seed_periods_today[3], amount="200.00")

        press_carry_forward(seed_user, seed_periods_today[3], seed_periods_today[4])

        assert _says(repair) == _out_of(seed_periods_today[3])
        assert repair.pay_period_id == seed_periods_today[4].id

    def test_a_bill_carried_twice(self, seed_user, seed_periods_today):
        """Two weeks on it is still unpaid: carried again, it still comes out of paycheck 3."""
        repair = placed_one_off(seed_user, seed_periods_today[3], amount="200.00")
        press_carry_forward(seed_user, seed_periods_today[3], seed_periods_today[4])

        with held_at(seed_periods_today[5].start_date + timedelta(days=1)):
            press_carry_forward(seed_user, seed_periods_today[4], seed_periods_today[5])

        assert _says(repair) == _out_of(seed_periods_today[3])
        assert repair.pay_period_id == seed_periods_today[5].id

    def test_two_that_say_different_things(self, seed_user, seed_periods_today):
        """Moved in one press: one was on top and stays so, and one he left out stays out."""
        planned = _made_to_say(
            placed_one_off(seed_user, seed_periods_today[3], name="Trip"), _ON_TOP,
        )
        paid_back = _made_to_say(
            placed_one_off(seed_user, seed_periods_today[3], name="Roof"), _LEFT_OUT,
        )
        repair = placed_one_off(seed_user, seed_periods_today[3], name="Repair")

        press_carry_forward(seed_user, seed_periods_today[3], seed_periods_today[4])

        assert _says(planned) == _ON_TOP
        assert _says(paid_back) == _LEFT_OUT
        assert _says(repair) == _out_of(seed_periods_today[3])
        assert {planned.pay_period_id, paid_back.pay_period_id, repair.pay_period_id} == {
            seed_periods_today[4].id,
        }

    @pytest.mark.parametrize("spent", [
        pytest.param("40.00", id="$60 left, in a new row each time"),
        pytest.param("100.00", id="none left, the empty row moving whole"),
    ])
    def test_what_an_envelope_has_left(self, seed_user, seed_periods_today, spent):
        """What a $100 envelope has left goes on coming out of paycheck 3, however far on.

        The envelope itself stays where it was spent, so it says only that it comes out.
        """
        party = placed_one_off(
            seed_user, seed_periods_today[3], name="Party", amount="100.00",
            is_envelope=True,
        )
        spend_on_payday(party, spent)

        press_carry_forward(seed_user, seed_periods_today[3], seed_periods_today[4])

        assert _says(party) == COMES_OUT
        assert _says(_row_in(party, seed_periods_today[4])) == _out_of(
            seed_periods_today[3],
        )

        with held_at(seed_periods_today[5].start_date + timedelta(days=1)):
            press_carry_forward(seed_user, seed_periods_today[4], seed_periods_today[5])

        assert _says(_row_in(party, seed_periods_today[5])) == _out_of(
            seed_periods_today[3],
        )


    def test_an_empty_row_he_has_since_answered_for(self, seed_user, seed_periods_today):
        """A spent envelope that was on top leaves an empty row on top in paycheck 4.

        He says that one comes out.  Carried on empty, it comes out of paycheck 4, as any
        expense that leaves an ended paycheck does.
        """
        party = _made_to_say(placed_one_off(
            seed_user, seed_periods_today[3], name="Party", amount="100.00",
            is_envelope=True,
        ), _ON_TOP)
        spend_on_payday(party, "100.00")
        press_carry_forward(seed_user, seed_periods_today[3], seed_periods_today[4])
        empty = _row_in(party, seed_periods_today[4])
        assert _says(empty) == _ON_TOP
        _made_to_say(empty, COMES_OUT)

        with held_at(seed_periods_today[5].start_date + timedelta(days=1)):
            press_carry_forward(seed_user, seed_periods_today[4], seed_periods_today[5])

        assert _says(empty) == _out_of(seed_periods_today[4])
        assert empty.pay_period_id == seed_periods_today[5].id


class TestMovedByHand:
    """The paycheck picked on the item's own form."""

    @staticmethod
    def _moved(auth_client, row, period):
        """Pick *period* on *row*'s form and save it; what *row* says then."""
        saved = submit_row_card(auth_client, row, pay_period_id=str(period.id))
        assert saved.status_code == 200, saved.data[:400]
        said = _says(row)
        assert row.pay_period_id == period.id
        return said

    def test_put_off_and_brought_back(self, auth_client, seed_user, seed_periods_today):
        """Paycheck 4 is running: put off to 6 it is on top, and back in 4 it comes out."""
        row = placed_one_off(seed_user, seed_periods_today[4])

        assert self._moved(auth_client, row, seed_periods_today[6]) == _ON_TOP
        assert self._moved(auth_client, row, seed_periods_today[4]) == COMES_OUT

    def test_out_of_an_ended_paycheck_and_back(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """From 3 to 4 to 6 it comes out of 3 all along, and back in 3 it names no other."""
        row = placed_one_off(seed_user, seed_periods_today[3])
        ended = _out_of(seed_periods_today[3])

        assert self._moved(auth_client, row, seed_periods_today[4]) == ended
        assert self._moved(auth_client, row, seed_periods_today[6]) == ended
        assert self._moved(auth_client, row, seed_periods_today[3]) == COMES_OUT

    def test_one_left_out_of_his_average_stays_out(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """No date changes that it was paid back."""
        row = _made_to_say(placed_one_off(seed_user, seed_periods_today[4]), _LEFT_OUT)

        assert self._moved(auth_client, row, seed_periods_today[6]) == _LEFT_OUT

    def test_a_save_that_moves_nothing_changes_nothing(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """A new amount on one he set on top in the running paycheck leaves it on top."""
        row = _made_to_say(placed_one_off(seed_user, seed_periods_today[4]), _ON_TOP)

        saved = submit_row_card(auth_client, row, estimated_amount="170.00")

        assert saved.status_code == 200, saved.data[:400]
        assert _says(row) == _ON_TOP

    def test_a_repeating_items_row_says_nothing(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """Rent moved from 3 to 4 by hand is no one-time expense."""
        rent = generate_row_of(
            make_expense_template(db.session, seed_user, amount="900.00"),
            seed_periods_today[3],
        )
        db.session.commit()

        assert self._moved(auth_client, rent, seed_periods_today[4]) == NOT_ASKED
