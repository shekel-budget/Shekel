"""What the owner is told about a row on another of their accounts (task#6030).

Which rows count is ``test_money_written_down_on_another_account``'s subject.
Here is what is SAID of them: the card's alert, its warning mark and its note,
the ADD and TRANSFER refusals, and the receipt of an import whose rules waited.

**A row on another account cannot be matched to this account's line as it
stands**, and every one of those sentences ended by saying to match it.  The
owner changes the row's account and matches it, or deletes it and records the
money once, or says the line is separate.

**Where every row is on the statement's own account the words do not change**,
which the tests that asserted them before this one still hold
(``test_what_add_refuses``, ``test_verdict``, ``test_what_the_page_says``).

The seeded bootstrap paycheck runs 2024-01-05 to 2024-01-18.  The figures and
the names are made up.
"""

from decimal import Decimal

import pytest

from app.enums import StatusEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.services.statement_match import file_new_swipes, review_set
from app.services.transaction_service import settle_transaction
from tests._cards import add_card, add_savings
from tests._empty import EMPTY_TUPLE
from tests._filed_lines import an_envelope
from tests._ledger_rows import a_purchase, a_transaction, an_unpriced_bill
from tests._made_transfers import make_transfer
from tests._review_pass import a_scope
from tests._statement_rows import a_rule, an_import
from tests._test_helpers import a_later_period, an_entered_day, generate_row_of

from ._on_two_accounts import (
    DAY,
    MERCHANT,
    a_line,
    held_as,
    into,
    press,
    refusal_of,
)


def _change_it_to(account_name):
    """Return how money on another account comes to be a line's on *account_name*."""
    return (
        f"Change that item on the grid so it is on {account_name}, and you can "
        "match it here.  If the item gives you no way to change its account, "
        f"delete it and record it once on {account_name}."
    )


#: The same for a line on the card's statement, which most of these are.
_CHANGE_IT = _change_it_to("Everyday Card")


@pytest.fixture(name="card")
def _card(seed_user):
    """The owner's credit card, whose statement these lines are on."""
    return add_card(seed_user, "Everyday Card")


@pytest.fixture(name="groceries")
def _groceries(seed_user):
    """Groceries, on Checking, where a card's charge is filed too."""
    return an_envelope(seed_user)


def _a_shop(seed_user, groceries, *, amount="50.00", account=None,
            description=MERCHANT):
    """Stage one shop in *groceries*, paid from Checking unless told otherwise."""
    return a_purchase(
        seed_user, groceries, amount=amount, description=description,
        purchased_on=DAY, account=account,
    )


class TestWhatToDoAboutIt:
    """The sentences the card's alert ends with, and a refusal repeats."""

    def test_one_row_is_named_with_its_account(self, seed_user, card, groceries):
        """$50.00 on Checking for the card's $54.12: the Decision's own words."""
        _a_shop(seed_user, groceries)

        held = held_as(seed_user, card, a_line(seed_user, card))

        assert held.which == "leaving that you have matched to no bank line"
        assert held.listed_rows == EMPTY_TUPLE
        assert held.what_to_do == (
            "Groceries: Food Lion ($50.00) is on Checking.  If this line is "
            f"that money, do not add it too.  {_CHANGE_IT}"
        )

    def test_rows_on_both_accounts_are_each_told_their_own_act(self, seed_user, card, groceries):
        """$12.00 on the card can be matched; $50.00 on Checking cannot."""
        _a_shop(seed_user, groceries, amount="12.00", account=card)
        _a_shop(seed_user, groceries)

        held = held_as(seed_user, card, a_line(seed_user, card))

        assert (len(held.rows), held.total) == (2, Decimal("-62.00"))
        assert held.what_to_do == (
            "Groceries: Food Lion ($12.00) is on Everyday Card.  If this line "
            "is that money, match it to that item instead of recording it "
            "here.  Groceries: Food Lion ($50.00) is on Checking.  If this "
            f"line is that money, do not add it too.  {_CHANGE_IT}"
        )

    def test_several_rows_are_named_account_by_account(self, seed_user, card, groceries):
        """Two shops on Checking, one on Rainy Day, and a bill only PLANNED on Checking.

        The plan alone says its paycheck (ruling#7804): the shops happened.
        """
        savings = add_savings(seed_user, "Rainy Day")
        _a_shop(seed_user, groceries)
        _a_shop(seed_user, groceries, amount="1250.00")
        _a_shop(seed_user, groceries, amount="7.00", account=savings)
        a_transaction(seed_user, name="Food Lion club", amount="30.00")

        said = held_as(seed_user, card, a_line(seed_user, card)).what_to_do

        assert (
            "Groceries: Food Lion ($50.00) and Groceries: Food Lion "
            "($1,250.00) are on Checking."
        ) in said
        assert "Groceries: Food Lion ($7.00) is on Rainy Day." in said
        assert (
            "Food Lion club ($30.00) is planned on Checking in the 01/05 - "
            "01/18 paycheck."
        ) in said
        assert said.endswith(
            f"If this line is one of those, do not add it too.  {_CHANGE_IT}",
        )
        assert said.count("If this line is") == 1

    def test_one_bill_planned_in_two_paychecks_is_named_in_each(self, seed_user, card):
        """The card's January 10 line is in one paycheck and nine days before the next.

        Two bills of one name and one figure on one account, so the paycheck
        is all that tells the owner which is which (ruling#7804).
        """
        club = a_transaction(seed_user, name="Food Lion club", amount="30.00")
        generate_row_of(club.template, a_later_period(seed_user))
        db.session.commit()

        said = held_as(seed_user, card, a_line(seed_user, card)).what_to_do

        assert said == (
            "Food Lion club ($30.00) is planned on Checking in the 01/05 - "
            "01/18 paycheck.  Food Lion club ($30.00) is planned on Checking "
            "in the 01/19 - 02/01 paycheck.  If this line is one of those, do "
            f"not add it too.  {_CHANGE_IT}"
        )

    def test_a_bill_paid_from_another_account_is_on_that_account(self, seed_user, card):
        """Planned on Rainy Day, paid from Checking: its money is on Checking.

        "On Rainy Day" would name the wrong account for the money, and the
        bill's own label says where it is planned.
        """
        bill = a_transaction(
            seed_user, name="Food Lion club", amount="30.00",
            account=add_savings(seed_user, "Rainy Day"),
        )
        settle_transaction(
            bill, tender_account_id=seed_user["account"].id,
            settle_day=an_entered_day(DAY),
        )
        db.session.commit()

        held = held_as(seed_user, card, a_line(seed_user, card))

        assert held.what_to_do.startswith(
            "Food Lion club (budgeted on Rainy Day) ($30.00) is on Checking.  ",
        )

    def test_a_row_here_suggested_for_another_line_still_says_which(
        self, seed_user, card, groceries,
    ):
        """$50.00 on the card is suggested for Shell; $51.00 is on Checking."""
        _a_shop(seed_user, groceries, account=card)
        _a_shop(seed_user, groceries, amount="51.00")
        statement = an_import(seed_user, card)
        a_line(
            seed_user, card, statement=statement, amount="-50.00",
            merchant="Shell",
        )
        line = a_line(seed_user, card, statement=statement)

        held = held_as(seed_user, card, line)

        assert [one.row.cash_amount for one in held.suggested_elsewhere] == [
            Decimal("-50.00"),
        ]
        assert held.what_to_do.startswith(
            "Groceries: Food Lion ($50.00) (suggested for Shell 2024-01-10) "
            "is on Everyday Card.  If this line is that money, match it to "
            "that item instead of recording it here.  Groceries: Food Lion "
            "($51.00) is on Checking.  ",
        )


class TestTheWarningMarksTitle:
    """It says which accounts, because a row elsewhere may be found by amount alone."""

    @pytest.mark.parametrize(("here", "planned", "where"), [
        (False, False, "on Checking"),
        (False, True, "planned on Checking"),
        (True, False, "on Everyday Card or on Checking"),
    ])
    def test_it_names_each_account_once(self, seed_user, card, groceries, here, planned, where):
        """Nothing named for the merchant or in its envelope is claimed."""
        if here:
            _a_shop(seed_user, groceries, amount="12.00", account=card)
        if planned:
            a_transaction(seed_user, name="Club dues", amount="54.12")
        else:
            _a_shop(seed_user, groceries)
            _a_shop(seed_user, groceries, amount="51.00")

        held = held_as(seed_user, card, a_line(seed_user, card))

        assert held.glyph_title == (
            "Your records already hold spending near this line that you have "
            f"matched to no bank line, {where}."
        )


class TestARefusal:
    """ADD and TRANSFER: which row, on which account, and how to answer."""

    def test_add_names_the_row_and_says_what_to_do(self, seed_user, card, groceries):
        """The whole refusal, for the shop on Checking."""
        _a_shop(seed_user, groceries)
        line = a_line(seed_user, card)
        db.session.commit()

        reason = refusal_of(press(seed_user, card, into(groceries, line)))

        assert reason == (
            "Food Lion, $54.12 on 2024-01-10, was not added: your records "
            "already hold $50.00 leaving that you have matched to no bank "
            "line, and this line could be that money.  Nothing was changed.  "
            "Groceries: Food Lion ($50.00) is on Checking.  If this line is "
            f"that money, do not add it too.  {_CHANGE_IT}  If this line is "
            "separate, say so, then add it again."
        )

    def test_transfer_says_not_to_make_a_transfer_of_it_too(self, seed_user, card):
        """$480.00 "Capital One payment" on Rainy Day, $500.00 leaving Checking."""
        a_transaction(
            seed_user, name="Capital One payment", amount="480.00",
            status=StatusEnum.DONE, settled_on=DAY,
            account=add_savings(seed_user, "Rainy Day"),
        )
        line = a_line(
            seed_user, seed_user["account"], amount="-500.00",
            merchant="Capital One",
        )
        db.session.commit()

        with pytest.raises(ValidationError) as caught:
            make_transfer(seed_user, line, card)
        db.session.rollback()

        assert str(caught.value) == (
            "Capital One, $500.00 on 2024-01-10, was not made a transfer: "
            "your records already hold $480.00 leaving that you have matched "
            "to no bank line, and this line could be that money.  Nothing was "
            "changed.  Capital One payment ($480.00) is on Rainy Day.  If this "
            "line is that money, do not make a transfer of it too.  Change "
            "that item on the grid so it is on Checking, and you can match it "
            "here.  If the item gives you no way to change its account, delete "
            "it and record it once on Checking.  If this line is separate, say "
            "so, then press Transfer again."
        )


class TestARuleThatWaits:
    """Its note on the card is brief, and its receipt says what to do once."""

    @staticmethod
    def _filed(seed_user, card, groceries):
        """File a $54.12 charge under Groceries' rule, and return ``(filing, item)``."""
        a_rule(
            seed_user, MERCHANT, template_id=groceries.template_id, account=card,
        )
        statement = an_import(seed_user, card)
        line = a_line(seed_user, card, statement=statement)
        scope = a_scope(seed_user, card)
        [item] = review_set(scope).creatable
        assert item.line.line_id == line.id
        return file_new_swipes(a_scope(seed_user, card), statement.id), item

    def test_the_note_leaves_what_to_do_to_the_cards_alert(self, seed_user, card, groceries):
        """It says where the row is, and never to match it."""
        _a_shop(seed_user, groceries)

        filing, item = self._filed(seed_user, card, groceries)

        why = (
            "your records already hold $50.00 leaving that you have matched "
            "to no bank line, on Checking, so recording it automatically could "
            "count the same money twice"
        )
        assert item.warning == (
            f"Your rule for this store didn't add this one: {why}.  "
            "Check those items before recording it as something new."
        )
        [withheld] = filing.withheld
        assert withheld.reason == why
        assert withheld.said_once == (
            "If a line is money on another account, do not add it too.  "
            f"{_CHANGE_IT}  If a line is separate, say so when you add it.",
        )

    def test_with_rows_on_both_accounts_the_receipt_says_both(self, seed_user, card, groceries):
        """The $12.00 on the card is matched; the $50.00 on Checking is not."""
        _a_shop(seed_user, groceries, amount="12.00", account=card)
        _a_shop(seed_user, groceries)

        filing, _ = self._filed(seed_user, card, groceries)

        [withheld] = filing.withheld
        assert (
            "$62.00 leaving that you have matched to no bank line, named for "
            "Food Lion or inside Groceries or on Checking, so"
        ) in withheld.reason
        first, second = withheld.said_once
        assert first == (
            "If a line is an item on Everyday Card, match it to that item."
        )
        assert second.startswith("If a line is money on another account, ")

    def test_a_deposits_rule_hands_the_receipt_the_same_advice(self, seed_user):
        """$300.00 received on Checking, and Rainy Day's $312.00 from the same payer.

        A deposit's rule is answered by a function of its own, which could
        hold the line back and leave the receipt saying only to check.
        """
        savings = add_savings(seed_user, "Rainy Day")
        a_transaction(
            seed_user, name="Acme refund", amount="300.00", income=True,
            status=StatusEnum.RECEIVED, settled_on=DAY,
        )
        a_rule(
            seed_user, "Acme", account=savings,
            income_category_id=seed_user["categories"]["Salary"].id,
        )
        statement = an_import(seed_user, savings)
        line = a_line(
            seed_user, savings, statement=statement, amount="312.00",
            merchant="Acme",
        )

        filing = file_new_swipes(a_scope(seed_user, savings), statement.id)

        [withheld] = filing.withheld
        assert withheld.line.line_id == line.id
        assert withheld.said_once == (
            "If a line is money on another account, do not add it too.  "
            f"{_change_it_to('Rainy Day')}  If a line is separate, say so "
            "when you add it.",
        )

    def test_with_every_row_here_the_receipt_adds_nothing(self, seed_user, card, groceries):
        """The control: today's note and today's receipt, word for word."""
        _a_shop(seed_user, groceries, amount="12.00", account=card)

        filing, item = self._filed(seed_user, card, groceries)

        [withheld] = filing.withheld
        assert withheld.said_once == EMPTY_TUPLE
        assert withheld.reason == (
            "your records already hold $12.00 leaving that no bank line "
            "explains, named for Food Lion or inside Groceries, so recording "
            "it automatically could count the same money twice"
        )
        assert item.warning.endswith(
            "Match it against those items before recording it as something new.",
        )


class TestARowElsewhereThatNothingCanPrice:
    """No line here can be matched to it, so the page does not say to."""

    @pytest.mark.parametrize("ruled", [True, False])
    @pytest.mark.parametrize("written_on", ["Checking", "Everyday Card"])
    def test_what_to_do_first_depends_on_the_account_it_is_on(
        self, seed_user, card, groceries, ruled, written_on,
    ):
        """A bill with no price on Checking, and the same on the card itself."""
        here = written_on == "Everyday Card"
        an_unpriced_bill(seed_user, card if here else seed_user["account"])
        if ruled:
            a_rule(
                seed_user, MERCHANT, template_id=groceries.template_id,
                account=card,
            )
        a_line(seed_user, card)

        [item] = review_set(a_scope(seed_user, card)).creatable

        gap = (
            "Shekel can't work out the amount of 1 of "
            f"{'your items on this account' if here else 'the items on your other accounts'}, "
            "so it couldn't compare it with this line"
        )
        first = (
            "check it against the items you already have" if here
            else "check that you haven't already written it down on another account"
        )
        assert item.warning == (
            f"Your rule for this store didn't add this one: {gap}.  "
            f"{first.capitalize()} before you add it."
            if ruled else f"Before you add this, {first}: {gap}."
        )
