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

from app import ref_cache
from app.enums import (
    MovementFigureSourceEnum,
    SettledDayBasisEnum,
    StatementSourceEnum,
    StatusEnum,
)
from app.extensions import db
from app.models.merchant_rule import MerchantRule
from app.models.statement_match import StatementMatch
from app.models.transaction_entry import TransactionEntry
from app.services import balance_at
from app.services.balance_at import BalanceContext
from app.services.card_cash_back import held_cash_back_item
from app.services.statement_match import (
    file_new_swipes,
    review_set,
    import_filed_acts,
)
from app.utils.dates import display_today
from tests._test_helpers import create_account_of_type
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_later_period,
    a_rule,
    a_scope,
    a_sighting,
    a_transaction,
    an_import,
    redeemed_by_hand,
)

from ._helpers import _story

#: Capital One's name for cash back, off the real files.
_CASH_BACK = "CASH BACK"

#: What the card is opened owing.
_OWED = Decimal("-800.00")

#: How a redemption's withheld sentence opens.
_THE_CARD_SAYS = "This card's statement calls this cash back, and "


@pytest.fixture(name="card")
def _card(app, db, seed_user):  # pylint: disable=unused-argument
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


def _entries():
    """Return every movement and purchase the app holds, on any account, by id."""
    return db.session.query(TransactionEntry).order_by(TransactionEntry.id).all()


class TestTheImportRecordsCashBackWithNoPress:
    """$25.00 of cash back on a card owing $800.00."""

    def test_a_card_with_NO_RULE_files_its_cash_back(
        self, app, db, seed_user, card,
    ):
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
        (entry,) = _entries()
        assert entry.transaction.template_id == held_cash_back_item(card.id).id
        assert entry.account_id == card.id
        # Money back: below zero in a spending row, as a refund is stored.
        assert entry.amount == Decimal("-25.00")
        assert entry.figure_source_id == ref_cache.movement_figure_source_id(
            MovementFigureSourceEnum.OBSERVED,
        )
        assert (entry.purchased_on, entry.settled_on) == (day, day)
        assert entry.settled_day_basis_id == ref_cache.settled_day_basis_id(
            SettledDayBasisEnum.OBSERVED,
        )
        (match,) = db.session.query(StatementMatch).all()
        assert match.filed_at_import is True
        assert {
            member.bank_statement_line_id for member in match.members
            if member.bank_statement_line_id is not None
        } == {line.id}
        (act,) = import_filed_acts(seed_user["user"].id, card.id)
        assert act.match_id == match.id
        # The card owes $25.00 less: -800.00 + 25.00 = -775.00.
        assert _balance(seed_user, card, day + timedelta(days=2)) == (
            Decimal("-775.00")
        )
        assert review_set(a_scope(seed_user, card)).unmatched == ()

    def test_a_RE_IMPORT_files_nothing(self, app, db, seed_user, card):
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
        assert [entry.amount for entry in _entries()] == [Decimal("-25.00")]

    def test_a_stored_INCOME_ANSWER_files_a_redemption_not_a_one_off(
        self, app, db, seed_user, card,
    ):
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
        (entry,) = _entries()
        assert entry.transaction.template_id == held_cash_back_item(card.id).id
        assert entry.transaction.category_id is None

    def test_the_same_words_on_CHECKING_file_nothing(
        self, app, db, seed_user, card,  # pylint: disable=unused-argument
    ):
        """Only a card holds cash back: on checking it is a deposit nobody answered."""
        checking = seed_user["account"]
        statement = _card_import(seed_user, checking)
        line = _cash_back(seed_user, statement, posted_on=_day(seed_user))
        db.session.commit()

        filing = _file(seed_user, checking, statement)

        assert filing.says_nothing is True
        assert _entries() == []
        assert [one.line_id for one in review_set(
            a_scope(seed_user, checking),
        ).unmatched] == [line.id]


class TestTheGuardsHoldCashBackBack:
    """Each of the three guards a rule-filed deposit gets, on a redemption."""

    def test_a_hand_redemption_of_the_SAME_figure_is_offered_as_its_match(
        self, app, db, seed_user, card,
    ):
        """Ruling#5675's own example: $25.00 already added by hand that day.

        The line is not filed: the app suggests the hand entry as its match, so
        nothing is counted twice and nothing is withheld either.
        """
        day = _day(seed_user)
        hand = redeemed_by_hand(seed_user, card, "25.00", on=day)
        statement = _card_import(seed_user, card)
        line = _cash_back(seed_user, statement, posted_on=day)
        db.session.commit()

        filing = _file(seed_user, card, statement)

        assert filing.says_nothing is True
        assert _entries() == [hand]
        (proposal,) = review_set(a_scope(seed_user, card)).proposals
        assert [one.line_id for one in proposal.lines] == [line.id]
        assert [row.row_id for row in proposal.rows] == [hand.id]

    def test_a_hand_redemption_the_books_ALREADY_HOLD_that_day_is_withheld(
        self, app, db, seed_user, card,
    ):
        """$5.00 written by hand on the day $25.00 arrives: held back, said why.

        Written by the guard and not refused by the door: the receipt's
        withheld lines are the ones written for the owner.
        """
        day = _day(seed_user)
        hand = redeemed_by_hand(seed_user, card, "5.00", on=day)
        statement = _card_import(seed_user, card)
        _cash_back(seed_user, statement, posted_on=day)
        db.session.commit()
        before = _balance(seed_user, card, day + timedelta(days=2))

        filing = _file(seed_user, card, statement)

        story = _story(filing)
        assert story["filed"] == 0
        assert story["refused"] == []
        (reason,) = story["withheld"]
        assert reason.startswith(
            f"{_THE_CARD_SAYS}your records already hold $5.00 arriving",
        )
        assert "could count the same money twice" in reason
        assert _entries() == [hand]
        assert _balance(seed_user, card, day + timedelta(days=2)) == before

    def test_income_on_CHECKING_at_the_same_figure_is_withheld_and_said_so(
        self, app, db, seed_user, card,
    ):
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
        before = [entry.id for entry in _entries()]

        filing = _file(seed_user, card, statement)

        assert _story(filing) == {"filed": 0, "refused": [], "withheld": [
            f"{_THE_CARD_SAYS}your records already hold $25.00 arriving that "
            f"you have matched to no bank line, on {checking.name}, so "
            f"recording it automatically could count the same money twice.  "
            f"Check those rows before recording it as something new.",
        ]}
        (held_back,) = filing.withheld
        assert held_back.said_once == (
            review_set(a_scope(seed_user, card))
            .recordable_inflows[0].already_held.said_once
        ) != ()
        assert [entry.id for entry in _entries()] == before
        assert held_cash_back_item(card.id) is None
        assert _balance(seed_user, card, day + timedelta(days=2)) == _OWED

    def test_a_redemption_the_pass_did_not_FINISH_LOOKING_at_is_withheld(
        self, app, db, seed_user, card,
    ):
        """Two of the card's money-in rows either side of the figure, a period back.

        The near tier contests the line and declines, so only the search gap
        sees the collision: the rows are in the period before the line, where
        the double-count guard does not look.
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
        assert story["refused"] == []
        (reason,) = story["withheld"]
        assert reason.startswith(
            f"{_THE_CARD_SAYS}this pass did not finish looking",
        )
        assert _entries() == []
        assert held_cash_back_item(card.id) is None

    def test_a_day_that_has_NOT_HAPPENED_YET_is_withheld_in_the_doors_words(
        self, app, db, seed_user, card,
    ):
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
        assert story["refused"] == []
        (reason,) = story["withheld"]
        assert "has not happened yet" in reason
        assert not reason.startswith(_THE_CARD_SAYS)
        assert _entries() == []
