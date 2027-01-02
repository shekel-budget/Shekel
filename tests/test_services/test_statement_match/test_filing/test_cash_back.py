"""A card's cash back is recorded at import with no press, under the rule-filing guards.

step#1038, task#5676, ruling#5675 (Josh 2026-12-21: "A: at import").  A line the
card's own statement calls cash back is a redemption under the card's Cash back
item whatever was answered (ruling#5568), so the import files it with no rule
and no press, held back only where a rule-filed deposit would be: the door
refuses its day, the pass did not finish looking, or the books may already
hold it.

The figures and the store are made up; the cash back name is the bank's own
word.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.enums import (
    StatementSourceEnum,
    StatusEnum,
)
from app.extensions import db
from app.models.merchant_rule import MerchantRule
from app.models.transaction import Transaction
from app.services import balance_at, transfer_service
from app.services.balance_at import BalanceContext
from app.services.statement_match import (
    file_new_swipes,
    review_set,
    import_filed_acts,
)
from app.utils.dates import display_today
from tests._card_items import held_cash_back_item, redeemed_by_hand
from tests._empty import EMPTY_LIST, EMPTY_TUPLE
from tests._events import BankDay, HowKnown, all_events, event, matches, undone_by
from tests._ledger_rows import a_transaction
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, a_rule, a_sighting, an_import
from tests._test_helpers import (
    a_later_period,
    an_entered_day,
    create_account_of_type,
    create_transfer,
)

from ._helpers import _story

#: Capital One's name for cash back, off the real files.
_CASH_BACK = "CASH BACK"

#: What the card is opened owing.
_OWED = Decimal("-800.00")

#: How a redemption's withheld sentence opens.
_THE_CARD_SAYS = "This card's statement calls this cash back, and "


@pytest.fixture(name="card")
def _card(seed_user):
    """The owner's one credit card, owing $800.00, with no rule at all."""
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Everyday Card",
        anchor_balance=_OWED,
    )
    db.session.commit()
    return card


def _day(seed_user, offset=5):
    """Return a day *offset* days into the seeded paycheck."""
    return seed_user["bootstrap_period"].start_date + timedelta(days=offset)


def _card_import(seed_user, account):
    """Stage one import of *account*'s card OFX."""
    return an_import(
        seed_user, account, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
    )


def _cash_back(seed_user, statement, amount="25.00", *, posted_on):
    """Stage one line of cash back coming in under *statement*."""
    return a_bank_line(
        seed_user, statement, amount=amount, posted_on=posted_on,
        description=_CASH_BACK, merchant=_CASH_BACK,
    )


def _file(seed_user, account, statement):
    """Run the import's filing for *statement*, as the import route does."""
    filing = file_new_swipes(a_scope(seed_user, account), statement.id)
    db.session.commit()
    return filing


def _balance(seed_user, account, day):
    """Return what the books say *account* holds on *day*."""
    return balance_at.balance_at(
        account,
        BalanceContext(
            user_id=seed_user["user"].id,
            scenario=seed_user["scenario"], as_of=day,
        ),
        day,
    )


def _row_of(redeemed):
    """Return the budget row the event *redeemed* was for."""
    (share,) = redeemed.shares
    return db.session.get(Transaction, share.plan.id)


class TestTheImportRecordsCashBackWithNoPress:
    """$25.00 of cash back on a card owing $800.00."""

    def test_a_card_with_no_rule_files_its_cash_back(self, seed_user, card):
        """An entry under the item, matched to the line, by no press; the card owes less.

        The card holds no rule at all, so the pre-check's rule half is false:
        this case grades its cash-back half, which a pass skipped before it
        derived anything would leave silent.
        """
        day = _day(seed_user)
        statement = _card_import(seed_user, card)
        line = _cash_back(seed_user, statement, posted_on=day)
        db.session.commit()

        filing = _file(seed_user, card, statement)

        assert db.session.query(MerchantRule).count() == 0
        assert _story(filing) == {"filed": 1, "withheld": [], "refused": []}
        # A redemption, never a deposit (ruling#5727): the deposit count's
        # captions ("as income", "no category yet") are false of it.
        assert (
            filing.outcome.deposited_count, filing.outcome.redeemed_count,
        ) == (0, 1)
        assert filing.filed_total == Decimal("25.00")
        (redeemed,) = all_events()
        assert _row_of(redeemed).template_id == held_cash_back_item(card.id).id
        assert redeemed.side.account_id == card.id
        # Money back: below zero in a spending row, as a refund is stored.
        assert redeemed.amount == Decimal("-25.00")
        assert redeemed.happened_on == day
        assert redeemed.side.bank_day == BankDay(day, HowKnown.BANK)
        (match,) = matches()
        assert match.filed_at_import is True
        assert match.line_ids == {line.id}
        (act,) = import_filed_acts(seed_user["user"].id, card.id)
        assert act.match_id == undone_by(match)
        # The card owes $25.00 less: -800.00 + 25.00 = -775.00.
        assert _balance(seed_user, card, day + timedelta(days=2)) == (
            Decimal("-775.00")
        )
        assert review_set(a_scope(seed_user, card)).unmatched == EMPTY_TUPLE

    def test_a_re_import_files_nothing(self, seed_user, card):
        """The second file sights the same line: no fresh line, no second entry."""
        day = _day(seed_user)
        first = _card_import(seed_user, card)
        line = _cash_back(seed_user, first, posted_on=day)
        db.session.commit()
        _file(seed_user, card, first)
        again = _card_import(seed_user, card)
        a_sighting(
            seed_user, again, line, description=_CASH_BACK, merchant=_CASH_BACK,
        )
        db.session.commit()

        filing = _file(seed_user, card, again)

        assert filing.says_nothing is True
        assert [one.amount for one in all_events()] == [Decimal("-25.00")]

    def test_a_stored_income_answer_files_a_redemption_not_a_one_off(self, seed_user, card):
        """An answer stored before ruling#5568 places nothing for cash back.

        Its category is not what the row is filed under: the item's own is,
        and the item is made with none.
        """
        salary = seed_user["categories"]["Salary"]
        a_rule(seed_user, _CASH_BACK, account=card, income_category_id=salary.id)
        statement = _card_import(seed_user, card)
        _cash_back(seed_user, statement, posted_on=_day(seed_user))
        db.session.commit()

        filing = _file(seed_user, card, statement)

        assert _story(filing) == {"filed": 1, "withheld": [], "refused": []}
        (redeemed,) = all_events()
        assert _row_of(redeemed).template_id == held_cash_back_item(card.id).id
        assert _row_of(redeemed).category_id is None

    @pytest.mark.usefixtures("card")
    def test_the_same_words_on_checking_file_nothing(self, seed_user):
        """Only a card holds cash back: on checking it is a deposit nobody answered."""
        checking = seed_user["account"]
        statement = _card_import(seed_user, checking)
        line = _cash_back(seed_user, statement, posted_on=_day(seed_user))
        db.session.commit()

        filing = _file(seed_user, checking, statement)

        assert filing.says_nothing is True
        assert not all_events()
        assert [one.line_id for one in review_set(
            a_scope(seed_user, checking),
        ).unmatched] == [line.id]


class TestTheGuardsHoldCashBackBack:
    """Each of the three guards a rule-filed deposit gets, on a redemption."""

    def test_a_hand_redemption_of_the_same_figure_is_matched_and_not_filed(self, seed_user, card):
        """Ruling#5675's own example: $25.00 already added by hand that day.

        The line is not filed: it is matched to the hand entry (ruling#7756), so
        nothing is counted twice and nothing is withheld either.  The card owes
        $25.00 less once, and the entry still says what he put down.
        """
        day = _day(seed_user)
        hand = event(redeemed_by_hand(seed_user, card, "25.00", on=day).side.id)
        statement = _card_import(seed_user, card)
        line = _cash_back(seed_user, statement, posted_on=day)
        db.session.commit()

        filing = _file(seed_user, card, statement)

        assert _story(filing) == {"filed": 0, "withheld": [], "refused": []}
        assert filing.matched_total == Decimal("25.00")
        (redeemed,) = all_events()
        assert (redeemed.ref, redeemed.amount) == (hand.ref, Decimal("-25.00"))
        assert redeemed.side.bank_day == BankDay(day, HowKnown.BANK)
        (match,) = matches()
        assert (match.line_ids, match.event_refs) == ({line.id}, {hand.ref})
        assert match.filed_at_import is True
        # -800.00 + 25.00 = -775.00, and not -750.00.
        assert _balance(seed_user, card, day + timedelta(days=2)) == Decimal("-775.00")

    def test_a_hand_redemption_the_books_already_hold_that_day_is_withheld(self, seed_user, card):
        """$5.00 written by hand on the day $25.00 arrives: held back, said why.

        Written by the guard and not refused by the door: the receipt's
        withheld lines are the ones written for the owner.
        """
        day = _day(seed_user)
        hand = event(redeemed_by_hand(seed_user, card, "5.00", on=day).side.id)
        statement = _card_import(seed_user, card)
        _cash_back(seed_user, statement, posted_on=day)
        db.session.commit()
        before = _balance(seed_user, card, day + timedelta(days=2))

        filing = _file(seed_user, card, statement)

        story = _story(filing)
        assert story["filed"] == 0
        assert story["refused"] == EMPTY_LIST
        (reason,) = story["withheld"]
        assert reason.startswith(
            f"{_THE_CARD_SAYS}your records already hold $5.00 arriving",
        )
        assert "could count the same money twice" in reason
        assert all_events() == (hand,)
        assert _balance(seed_user, card, day + timedelta(days=2)) == before

    def test_income_on_checking_at_the_same_figure_is_withheld_and_said_so(self, seed_user, card):
        """$25.00 the owner wrote down as received on Checking, and the card's line.

        The one row that could be it is on another account (step#5197), and no
        name is in common: the exact figure is what asks.  The receipt says
        which account it is on, and what to do about it once, after the lines.
        """
        day = _day(seed_user)
        checking = seed_user["account"]
        a_transaction(
            seed_user, name="Rewards", amount="25.00", income=True,
            status=StatusEnum.RECEIVED, settled_on=day,
        )
        statement = _card_import(seed_user, card)
        _cash_back(seed_user, statement, posted_on=day)
        db.session.commit()
        before = all_events()

        filing = _file(seed_user, card, statement)

        assert _story(filing) == {"filed": 0, "refused": [], "withheld": [
            f"{_THE_CARD_SAYS}your records already hold $25.00 arriving that "
            f"you have matched to no bank line, on {checking.name}, so "
            f"recording it automatically could count the same money twice.  "
            f"Check those items before recording it as something new.",
        ]}
        (held_back,) = filing.withheld
        assert held_back.said_once == (
            review_set(a_scope(seed_user, card))
            .recordable_inflows[0].already_held.said_once
        ) != EMPTY_TUPLE
        assert all_events() == before
        assert held_cash_back_item(card.id) is None
        assert _balance(seed_user, card, day + timedelta(days=2)) == _OWED

    @pytest.mark.parametrize("paid", [False, True], ids=["planned", "paid"])
    def test_a_payment_to_the_card_does_not_hold_it(self, seed_user, card, paid):
        """$400.00 from Checking and $25.00 of cash back, days apart: two different things.

        A Decision on step#5198.  Held by the payment, the card told the owner
        to delete it if the two were the same money, which they never are: the
        bank names them apart.  Paid counts as planned does, until a line of
        the card's statement is matched to it.
        """
        self._transfer_in(seed_user, card, "400.00", paid=paid)
        day = _day(seed_user)
        statement = _card_import(seed_user, card)
        _cash_back(seed_user, statement, posted_on=day)
        db.session.commit()
        before = _balance(seed_user, card, day + timedelta(days=4))

        filing = _file(seed_user, card, statement)

        assert _story(filing) == {"filed": 1, "withheld": [], "refused": []}
        assert _balance(seed_user, card, day + timedelta(days=4)) == (
            before + Decimal("25.00")
        )

    def test_a_transfer_of_exactly_the_figure_still_holds_it(self, seed_user, card):
        """$25.00 planned into the card, and $25.00 of cash back: asked about, as before.

        The owner may have written the cash back down as a transfer, and an
        import files with nobody there to notice.
        """
        self._transfer_in(seed_user, card, "25.00", paid=False)
        statement = _card_import(seed_user, card)
        _cash_back(seed_user, statement, posted_on=_day(seed_user))
        db.session.commit()

        filing = _file(seed_user, card, statement)

        story = _story(filing)
        assert (story["filed"], story["refused"]) == (0, EMPTY_LIST)
        (reason,) = story["withheld"]
        assert reason.startswith(
            f"{_THE_CARD_SAYS}your records already hold $25.00 arriving",
        )
        assert held_cash_back_item(card.id) is None

    @staticmethod
    def _transfer_in(seed_user, card, amount, *, paid):
        """Stage *amount* from Checking to *card* in the seeded paycheck, seven days in."""
        due = _day(seed_user, 7)
        transfer = create_transfer(
            seed_user, seed_user["account"], card, seed_user["bootstrap_period"],
            amount=Decimal(amount), due_date=due,
        )
        db.session.commit()
        if paid:
            transfer_service.settle_transfer(
                transfer.id, seed_user["user"].id,
                side_days=(
                    transfer_service.SideDay(
                        transfer.from_account_id, an_entered_day(due),
                    ),
                ),
            )
            db.session.commit()

    def test_a_redemption_the_pass_did_not_finish_looking_at_is_withheld(self, seed_user, card):
        """Two of the card's money-in rows either side of the figure, a period back.

        The near tier contests the line and declines, and that is the reason
        the card gives: the double-count guard, which counts both rows, is
        asked only where the pass finished looking.
        """
        a_transaction(
            seed_user, name="Maybe this one", amount="1496.00", income=True,
            account=card,
        )
        a_transaction(
            seed_user, name="Or this one", amount="1504.00", income=True,
            account=card,
        )
        later = a_later_period(seed_user)
        statement = _card_import(seed_user, card)
        _cash_back(seed_user, statement, "1500.00", posted_on=later.start_date)
        db.session.commit()
        filing = _file(seed_user, card, statement)

        story = _story(filing)
        assert story["filed"] == 0
        assert story["refused"] == EMPTY_LIST
        (reason,) = story["withheld"]
        assert reason.startswith(
            f"{_THE_CARD_SAYS}this pass did not finish looking",
        )
        assert not all_events()
        assert held_cash_back_item(card.id) is None

    def test_a_day_that_has_not_happened_yet_is_withheld_in_the_doors_words(self, seed_user, card):
        """The door's own refusal, as a sentence and not a refusal on the receipt."""
        statement = _card_import(seed_user, card)
        _cash_back(
            seed_user, statement,
            posted_on=display_today() + timedelta(days=7),
        )
        db.session.commit()

        filing = _file(seed_user, card, statement)

        story = _story(filing)
        assert story["filed"] == 0
        assert story["refused"] == EMPTY_LIST
        (reason,) = story["withheld"]
        assert "has not happened yet" in reason
        assert not reason.startswith(_THE_CARD_SAYS)
        assert not all_events()
