"""What can be done with a grid item, in each state, and why what cannot be is refused.

Every page draws an item's acts from this one list (step#7758), so what each kind offers in
each state is written out here whole: an act dropped from a state, or one that appears in a
state it means nothing in, fails by name.  The items are real rows; what a page has read of
them is stated by each case, since the list asks nothing again.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from app.enums import CardItemKindEnum
from app.extensions import db
from app.services import item_acts
from app.services.card_item import CARD_ITEM_WORDS
from app.services.entry_service import PurchaseList
from app.services.item_acts import (
    ActKey,
    DeleteReads,
    PaidReads,
    PurchaseMatches,
    RowReads,
    TransferReads,
    WhyNot,
)
from app.services.money_moved import NamedLine, NamedMatch
from app.services.planned_and_spent import PlannedAndSpent
from app.services.unplanned_paycheck import UnplannedPaycheck
from app.utils.dates import display_today
from tests._cards import add_card
from tests._empty import EMPTY_TUPLE
from tests._events import bought, paid
from tests._plans import a_plan, savings_of
from tests._test_helpers import (
    cancelled_by_hand,
    create_settled_transfer,
    create_transfer,
    generate_row_of,
    make_expense_template,
)
from tests._unplanned import set_aside

_OPEN = PaidReads(undo_refusal=None, matches=())


def _money(planned="120.00", spent="0.00", taken="0.00"):
    """What an item was to cost, what was spent on it and what came out of it."""
    return PlannedAndSpent(
        planned=Decimal(planned), spent=Decimal(spent), taken=Decimal(taken),
    )


def _purchases(row, *lines, closed=None, card_item=None):
    """An envelope's purchase list holding *lines*, of which the acts ask only whether any is."""
    return PurchaseList(
        lines=list(lines), money=_money(), accounts=(row.account,),
        tick_cards=(), owner_viewing=True, closed=closed, card_item=card_item,
    )


def _reads(**said):
    """What a page has read of a row: an open bill planned at $120.00 unless said otherwise."""
    return replace(
        RowReads(
            money=_money(), credit_cards=(), purchases=None, unplanned=None, paid=None,
            set_back_refusal=None, delete=DeleteReads(),
        ),
        **said,
    )


def _match(day, match_id=7):
    """A match with the bank's line of *day* in December."""
    return NamedMatch(
        match_id=match_id, account_id=1, filed_at_import=False, others=0,
        line=NamedLine(line_id=match_id, posted_on=date(2026, 12, day), amount=Decimal("-120.00")),
    )


def _laid_out(acts):
    """``{place: [each act's whole name]}``, in the order each place shows them."""
    return {
        "main": None if acts.main is None else acts.main.words,
        "second": [act.words for act in acts.second],
        "foot": [act.words for act in acts.foot],
        "menu": [act.words for act in acts.menu],
    }


@pytest.fixture(name="bill")
def _bill(seed_user):
    """An open one-time bill on checking."""
    row = a_plan(seed_user, "Water", "120.00")
    db.session.commit()
    return row


@pytest.fixture(name="envelope")
def _envelope(seed_user):
    """An open envelope of $120.00 on checking."""
    row = a_plan(seed_user, "Groceries", "120.00", is_envelope=True)
    db.session.commit()
    return row


class TestAnUnpaidItem:
    """What it was opened for stands first; Edit and Move under it; the rest in the menu."""

    def test_a_bill(self, seed_user, bill):
        """Paid, or on the card; a bill of its own can be made to repeat."""
        visa = add_card(seed_user)

        acts = item_acts.row_acts(bill, _reads(credit_cards=(visa,)))

        assert _laid_out(acts) == {
            "main": f"Paid from {seed_user['account'].name}",
            "second": ["Put on credit card"],
            "foot": ["Edit", "Move"],
            "menu": ["Skip it this time", "Make it repeat", "Delete it"],
        }
        assert [act.why_not for act in acts.all] == [None] * 7

    def test_a_recurring_bill_leads_to_its_item(self, seed_user, seed_periods_today):
        """In place of making it repeat, which it does."""
        template = make_expense_template(db.session, seed_user)
        row = generate_row_of(template, seed_periods_today[4])
        db.session.commit()

        acts = item_acts.row_acts(row, _reads())

        assert acts.find(ActKey.REPEAT) is None
        assert acts.find("recurring").words == "Open the recurring item"

    def test_a_deposit(self, seed_user):
        """Received, never on a card; skipping it says no money comes in."""
        pay = a_plan(seed_user, "Bonus", "120.00", is_income=True)
        db.session.commit()

        acts = item_acts.row_acts(pay, _reads())

        assert _laid_out(acts) == {
            "main": f"Received in {seed_user['account'].name}",
            "second": [],
            "foot": ["Edit", "Move"],
            "menu": ["Skip it this time", "Make it repeat", "Delete it"],
        }
        assert acts.find("skip").does == "Stays on the grid, crossed out. No money comes in."
        assert acts.find("delete").does == "Takes this one deposit off the grid."

    def test_an_envelope(self, envelope):
        """A purchase first, and Close beside Edit and Move."""
        acts = item_acts.row_acts(envelope, _reads(purchases=_purchases(envelope)))

        assert _laid_out(acts) == {
            "main": "Add purchase",
            "second": [],
            "foot": ["Edit", "Move", "Close envelope"],
            "menu": ["Skip it this time", "Make it repeat", "Delete it"],
        }

    def test_a_transfer(self, seed_user, seed_periods_today):
        """Mark paid, and no Delete, which its window never had."""
        xfer = create_transfer(
            seed_user, seed_user["account"], savings_of(seed_user), seed_periods_today[4],
        )
        db.session.commit()

        acts = item_acts.transfer_acts(xfer, TransferReads(paid=None, set_back_refusal=None))

        assert _laid_out(acts)["main"] == "Mark paid"
        assert _laid_out(acts)["foot"] == ["Edit", "Move"]
        assert acts.find("skip").does == "Stays on the grid, crossed out. No money moves."
        assert acts.find("delete") is None


class TestPuttingABillOnACard:
    """Offered where it means something, and refused in words where it does not."""

    def test_with_no_card_it_says_so_and_asks_for_one(self, bill):
        """The page puts the way to add one beside the words."""
        credit = item_acts.row_acts(bill, _reads()).find("credit")

        assert credit.why_not == WhyNot(
            "There is no credit card in Shekel to put it on.", needs_a_card=True,
        )

    def test_nothing_to_put_there(self, seed_user, bill):
        """A $0.00 bill: the amount comes first."""
        visa = add_card(seed_user)

        credit = item_acts.row_acts(
            bill, _reads(credit_cards=(visa,), money=_money("0.00")),
        ).find("credit")

        assert credit.why_not == WhyNot(
            "Water is $0.00, so there is nothing to put on the card. "
            "Type what it cost first."
        )

    def test_a_bill_that_lives_on_the_only_card_offers_none(self, seed_user):
        """Paid already means that card (ruling#3225)."""
        visa = add_card(seed_user)
        row = a_plan(seed_user, "Music", "11.00", account=visa)
        db.session.commit()

        acts = item_acts.row_acts(row, _reads())

        assert acts.main.words == "Paid from Visa"
        assert acts.find("credit") is None

    def test_a_bill_that_lives_on_a_card_names_the_other(self, seed_user):
        """"Credit card" would not say which, its own being one; two others are picked from."""
        visa, amex, store = (add_card(seed_user, name=name) for name in ("Visa", "Amex", "Store"))
        row = a_plan(seed_user, "Music", "11.00", account=visa)
        db.session.commit()

        assert [
            item_acts.row_acts(row, _reads(credit_cards=others)).find("credit").words
            for others in ((amex,), (amex, store))
        ] == ["Put on Amex", "Put on credit card"]


class TestClosingAnEnvelope:
    """Its line says what the close records, worked by hand."""

    @pytest.mark.parametrize(("spent", "says"), [
        ("80.00", "$40.00 goes back to {checking}."),
        ("120.00", "Nothing is left in it."),
        ("150.00", "Nothing is left in it."),
    ])
    def test_what_is_left_goes_back(self, seed_user, envelope, spent, says):
        """120 - 80 = $40.00 left; at the plan or past it, nothing is."""
        acts = item_acts.row_acts(envelope, _reads(
            money=_money(spent=spent), purchases=_purchases(envelope, "a purchase"),
        ))

        assert acts.find("close").does == says.format(checking=seed_user["account"].name)

    def test_with_nothing_bought_it_records_the_whole_plan(self, envelope):
        """The close books $120.00 as spent, so nothing goes back and the line says so."""
        acts = item_acts.row_acts(envelope, _reads(purchases=_purchases(envelope)))

        assert acts.find("close").does == "Records the whole $120.00 as spent."


class TestTheMoneySetAsideForOneTimeExpenses:
    """Putting back what is left of it heads it, once its paycheck is under way."""

    @pytest.fixture(name="unplanned")
    @staticmethod
    def _unplanned(seed_user, seed_periods_today):
        """The $120.00 set aside in the running paycheck."""
        _item, (row,) = set_aside(seed_user, seed_periods_today[4], amount="120.00")
        return row

    @staticmethod
    def _acts(row, *, has_begun=True, taken="0.00", is_open=True):
        """Its acts, $120.00 set aside and *taken* of it gone on one-time expenses."""
        money = _money(taken=taken)
        return item_acts.row_acts(row, _reads(
            money=money, purchases=_purchases(row),
            unplanned=UnplannedPaycheck(
                money=money, came_out=(), on_top=(), is_open=is_open, has_begun=has_begun,
            ),
            paid=None if is_open else _OPEN,
        ))

    def test_what_is_left_can_be_put_back(self, seed_user, unplanned):
        """$120.00 less $30.00: the button names the $90.00, and a purchase stands under it."""
        acts = self._acts(unplanned, taken="30.00")

        assert acts.main.words == "Put $90.00 back"
        assert acts.main.does == f"$90.00 goes back to {seed_user['account'].name}."
        assert [act.words for act in acts.second] == ["Add purchase"]
        assert [act.words for act in acts.foot] == ["Edit", "Move"]

    @pytest.mark.parametrize("said", [{"has_begun": False}, {"taken": "120.00"}])
    def test_with_nothing_to_put_back_a_purchase_heads_it(self, unplanned, said):
        """Its paycheck has not begun, or it is all used: no button that would do nothing."""
        acts = self._acts(unplanned, **said)

        assert acts.main.words == "Add purchase"
        assert acts.find("close") is None

    def test_once_closed(self, unplanned):
        """It reopens as any envelope does, and nothing on it is left to edit."""
        paid(unplanned)
        db.session.commit()

        acts = self._acts(unplanned, is_open=False)

        assert acts.main.words == "Add a purchase"
        assert [act.words for act in acts.foot] == ["Reopen"]


class TestAPaidItem:
    """What happened can be taken back; a plan's acts are gone."""

    def test_a_bill(self, bill):
        """Undo, in one word."""
        paid(bill, on=display_today())
        db.session.commit()

        assert _laid_out(item_acts.row_acts(bill, _reads(paid=_OPEN))) == {
            "main": None,
            "second": [],
            "foot": ["Edit", "Undo"],
            "menu": ["Make it repeat", "Delete it"],
        }

    def test_an_envelope_still_takes_a_purchase(self, envelope):
        """Closed, it is reopened, and a purchase found late goes straight in (ruling#4901)."""
        bought(envelope, Decimal("80.00"), display_today())
        paid(envelope)
        db.session.commit()

        assert _laid_out(item_acts.row_acts(envelope, _reads(
            paid=_OPEN, purchases=_purchases(envelope, "a purchase"),
        ))) == {
            "main": "Add a purchase",
            "second": [],
            "foot": ["Edit", "Reopen"],
            "menu": ["Make it repeat", "Delete it"],
        }

    def test_one_that_takes_no_more_says_why(self, envelope):
        """The add door's own words stand in place of the form."""
        paid(envelope, on=display_today())
        db.session.commit()

        acts = item_acts.row_acts(envelope, _reads(
            paid=_OPEN, purchases=_purchases(envelope, closed="Groceries was paid whole."),
        ))

        assert acts.main.why_not == WhyNot("Groceries was paid whole.")

    def test_a_transfer(self, seed_user, seed_periods_today):
        """Undo, and nothing that plans it."""
        xfer = create_settled_transfer(
            seed_user, seed_user["account"], savings_of(seed_user), seed_periods_today[4],
        )
        db.session.commit()

        acts = item_acts.transfer_acts(xfer, TransferReads(paid=_OPEN, set_back_refusal=None))

        assert acts.main is None
        assert [act.words for act in acts.foot] == ["Edit", "Undo"]
        assert acts.find("skip") is None

    def test_a_cards_own_item_takes_a_charge_and_never_repeats(self, envelope):
        """Its Fees: each entry is a charge, and the row is not one that repeats."""
        paid(envelope, on=display_today())
        db.session.commit()

        acts = item_acts.row_acts(envelope, _reads(paid=_OPEN, purchases=_purchases(
            envelope, card_item=CARD_ITEM_WORDS[CardItemKindEnum.FEE],
        )))

        assert acts.main.words == "Add a charge"
        assert acts.find("repeat") is None
        assert acts.find("recurring") is None


class TestWhatTheBankHas:
    """An act a bank line stands in the way of names the line and leads to its match."""

    @pytest.mark.parametrize(("days", "says"), [
        ((22,), "Your bank's Dec 22 line is matched to this."),
        ((22, 23), "Your bank's Dec 22 and Dec 23 lines are matched to this."),
        ((22, 22), "Your bank's two Dec 22 lines are matched to this."),
    ])
    def test_a_matched_payment_is_neither_undone_nor_deleted(self, bill, days, says):
        """One line for a bill; a transfer can have one on each account."""
        paid(bill, on=display_today())
        db.session.commit()
        matches = tuple(_match(day, number) for number, day in enumerate(days))

        acts = item_acts.row_acts(bill, _reads(paid=PaidReads(None, matches)))

        for key in ("undo", "delete"):
            assert acts.find(key).why_not == WhyNot(says, matches)

    def test_what_the_item_itself_refuses_is_said_first(self, bill):
        """Undoing the match would not free it, so no match is offered as the way out."""
        paid(bill, on=display_today())
        db.session.commit()

        undo = item_acts.row_acts(
            bill, _reads(paid=PaidReads("It is a card's own.", (_match(22),))),
        ).find("undo")

        assert undo.why_not == WhyNot("It is a card's own.")

    @pytest.mark.parametrize(("count", "held", "lines", "says"), [
        (1, 1, 1, "Its purchase is matched to a bank line."),
        (2, 2, 2, "Its 2 purchases are matched to bank lines."),
        (1, 3, 1, "1 of its 3 purchases is matched to a bank line."),
        (2, 3, 1, "2 of its 3 purchases are matched to a bank line."),
    ])
    def test_a_matched_purchase_keeps_its_envelope(self, envelope, count, held, lines, says):
        """Deleting the envelope would take the purchase the bank has."""
        matches = tuple(_match(22, number) for number in range(lines))

        delete = item_acts.row_acts(envelope, _reads(
            purchases=_purchases(envelope, "a purchase"),
            delete=DeleteReads(matched=PurchaseMatches(count, held, matches)),
        )).find("delete")

        assert delete.why_not == WhyNot(says, matches)

    def test_the_delete_doors_own_refusal_is_said_first(self, bill):
        """What the row refuses stands whatever is matched."""
        delete = item_acts.row_acts(
            bill, _reads(delete=DeleteReads(refusal="Water is in a closed year.")),
        ).find("delete")

        assert delete.why_not == WhyNot("Water is in a closed year.")
        assert delete.does is None


class TestSkipping:
    """An item left out this once, and the way back."""

    def test_an_envelope_that_holds_a_purchase_says_what_to_do(self, envelope):
        """The door's own sentence, before the press."""
        bought(envelope, Decimal("40.00"), display_today())
        db.session.commit()

        skip = item_acts.row_acts(
            envelope, _reads(purchases=_purchases(envelope, "a purchase")),
        ).find("skip")

        assert skip.why_not == WhyNot(
            "Groceries holds 1 purchase ($40.00). Remove it to skip Groceries, "
            "or close Groceries at what was spent."
        )

    def test_a_skipped_item_is_put_back_edited_or_deleted(self, bill):
        """Nothing else means anything while it is skipped."""
        cancelled_by_hand(db.session, bill)

        assert _laid_out(item_acts.row_acts(bill, _reads())) == {
            "main": "Put it back",
            "second": [],
            "foot": ["Edit"],
            "menu": ["Delete it"],
        }

    def test_one_that_may_not_be_planned_again_says_why(self, bill):
        """The status door's reason, where the button would be."""
        cancelled_by_hand(db.session, bill)

        acts = item_acts.row_acts(bill, _reads(set_back_refusal="Checking opens after it."))

        assert acts.main.why_not == WhyNot("Checking opens after it.")


class TestTheCompanionsPage:
    """One act a card, in the words picked for that page."""

    def test_a_bill(self, bill):
        """Mark Paid."""
        acts = item_acts.companion_acts(bill, holds_purchases=False, reopen_refusals={})

        assert [act.words for act in acts.all] == ["Mark Paid"]

    @pytest.mark.parametrize(("holds", "says"), [
        (True, "Close this envelope"), (False, "All spent, nothing to list"),
    ])
    def test_an_envelope(self, envelope, holds, says):
        """Named for whether anything is listed under it (ruling#7349)."""
        acts = item_acts.companion_acts(envelope, holds_purchases=holds, reopen_refusals={})

        assert [act.words for act in acts.all] == [says]

    @pytest.mark.parametrize(("refusal", "why_not"), [
        (None, None), ("The owner closed it.", WhyNot("The owner closed it.")),
    ])
    def test_a_closed_row(self, bill, refusal, why_not):
        """Opened again, or the reason it is not theirs to."""
        paid(bill, on=display_today())
        db.session.commit()

        (undo,) = item_acts.companion_acts(
            bill, holds_purchases=False, reopen_refusals={bill.id: refusal},
        ).all

        assert (undo.words, undo.why_not) == ("Undo, open it again", why_not)

    def test_a_skipped_row_offers_nothing(self, bill):
        """It is the owner's to put back."""
        cancelled_by_hand(db.session, bill)

        assert item_acts.companion_acts(
            bill, holds_purchases=False, reopen_refusals={},
        ).all == EMPTY_TUPLE
