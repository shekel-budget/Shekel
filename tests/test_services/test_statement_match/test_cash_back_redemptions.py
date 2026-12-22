"""A card's cash-back lines are redemptions under its one Cash back item.

step#1038, task#5635, ruling#5568: "The card owns one 'Cash back' item, and
every redemption is an entry under it: an imported cash-back line lands there
by itself".  A line the card's own statement calls cash back is a redemption
before any answer the owner gave is read, as a payment to the card is a
payment; the income door records it as a row of the item, owning the line's
figure, settled on the day the card credited it.

The figures and the store are made up; the cash back names are the bank's own
words.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatementSourceEnum, StatusEnum, TxnTypeEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.card_cash_back_item import CardCashBackItem
from app.models.merchant_rule import MerchantRule
from app.models.statement_match import StatementMatch
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services import balance_at, statement_match
from app.services.balance_at import BalanceContext
from app.services.card_cash_back import CASH_BACK_ITEM_NAME, held_cash_back_item
from app.services.statement_match import (
    IncomeCreation,
    RuleAnswer,
    merchant_directory,
    review_set,
    state_rules,
)
from app.services.statement_match._card_sections import to_explain_sections
from app.services.statement_match._panel import AddAct
from app.services.statement_match._rules import LinePipeline
from tests._test_helpers import create_account_of_type
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_rule,
    a_scope,
    a_statement,
    a_transaction,
    add_income,
    an_answers,
    an_import,
)

#: Capital One's two names for cash back, off the real files.
_CASH_BACK = ("CASH BACK", "CREDIT-CASH BACK REWARD")
_STORE = "Corner Market"

#: What the card is opened owing.
_OWED = Decimal("-800.00")


@pytest.fixture(name="card")
def _card(app, db, seed_user):  # pylint: disable=unused-argument
    """The owner's one credit card, owing $800.00."""
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Everyday Card",
        anchor_balance=_OWED,
    )
    db.session.commit()
    return card


def _day(seed_user, offset=5):
    """Return a day *offset* days into the seeded paycheck."""
    return seed_user["bootstrap_period"].start_date + timedelta(days=offset)


def _money_in(seed_user, account, merchant, amount, *, offset=5):
    """Stage and commit one line of money coming in on *account*'s card OFX."""
    line = a_bank_line(
        seed_user,
        an_import(
            seed_user, account, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
        ),
        amount=amount, posted_on=_day(seed_user, offset),
        description=merchant, merchant=merchant,
    )
    db.session.commit()
    return line


def _recorded(seed_user, account, line):
    """Send *line* to the income door and commit what it wrote."""
    recorded = add_income(
        seed_user, IncomeCreation(line_id=line.id), account=account,
    )
    db.session.commit()
    return recorded


def _balance(seed_user, account):
    """Return what the books say *account* holds two days after the line."""
    day = _day(seed_user, 7)
    return balance_at.balance_at(
        account,
        BalanceContext(
            user_id=seed_user["user"].id,
            scenario=seed_user["scenario"], as_of=day,
        ),
        day,
    )


def _income_rows():
    """Return every live income row the app holds, on any account."""
    return db.session.query(Transaction).filter(
        Transaction.transaction_type_id
        == ref_cache.txn_type_id(TxnTypeEnum.INCOME),
        Transaction.is_deleted.is_(False),
    ).all()


def _one_card(seed_user, account):
    """Return the inbox's only card, as the Reconcile page builds it."""
    (section,) = to_explain_sections(review_set(a_scope(seed_user, account)))
    (only,) = section.cards
    return only


class TestTheImportRecordsARedemption:
    """$15.00 of cash back on a card owing $800.00."""

    @pytest.mark.parametrize("name", _CASH_BACK)
    def test_it_is_a_row_of_the_cards_Cash_back_item(
        self, app, db, seed_user, card, name,
    ):
        """The row is the item's, owns $15.00, is dated and settled that day."""
        checking = seed_user["account"]
        line = _money_in(seed_user, card, name, "15.00")
        held = _balance(seed_user, checking)

        recorded = _recorded(seed_user, card, line)

        row = db.session.get(Transaction, recorded.transaction_id)
        item = held_cash_back_item(card.id)
        assert row.template_id == item.id
        assert item.name == CASH_BACK_ITEM_NAME
        assert item.account_id == card.id
        assert row.account_id == card.id
        # The row owns the line's figure, beside the flag a row of a many-row
        # definition carries for one (R-BAL43).
        assert row.estimated_amount == Decimal("15.00")
        assert row.is_override is True
        assert row.due_date == line.posted_on
        assert row.status_id == ref_cache.status_id(StatusEnum.RECEIVED)
        assert recorded.amount == Decimal("15.00")
        match = db.session.get(StatementMatch, recorded.match_id)
        assert [
            member.bank_statement_line_id for member in match.members
            if member.bank_statement_line_id is not None
        ] == [
            line.id,
        ]
        # The card owes $15.00 less: -800.00 + 15.00 = -785.00.  Checking is
        # untouched: cash back is not money coming into it.
        assert _balance(seed_user, card) == Decimal("-785.00")
        assert _balance(seed_user, checking) == held
        assert review_set(a_scope(seed_user, card)).unmatched == ()

    def test_a_second_one_is_a_second_row_of_the_same_item(
        self, app, db, seed_user, card,
    ):
        """Two redemptions in one paycheck, two days apart: one item, two rows."""
        first = _recorded(
            seed_user, card, _money_in(seed_user, card, _CASH_BACK[0], "15.00"),
        )
        second = _recorded(
            seed_user, card,
            _money_in(seed_user, card, _CASH_BACK[1], "25.00", offset=7),
        )

        rows = [
            db.session.get(Transaction, recorded.transaction_id)
            for recorded in (first, second)
        ]
        assert rows[0].template_id == rows[1].template_id
        assert rows[0].pay_period_id == rows[1].pay_period_id
        assert [row.estimated_amount for row in rows] == [
            Decimal("15.00"), Decimal("25.00"),
        ]
        assert db.session.query(CardCashBackItem).count() == 1

    def test_a_second_one_the_SAME_day_is_refused_and_writes_nothing(
        self, app, db, seed_user, card,
    ):
        """The item answers one row a day, refused with a sentence, not a 500."""
        _recorded(
            seed_user, card, _money_in(seed_user, card, _CASH_BACK[0], "15.00"),
        )
        again = _money_in(seed_user, card, _CASH_BACK[1], "25.00")

        with pytest.raises(ValidationError, match="already holds a cash back"):
            add_income(
                seed_user, IncomeCreation(line_id=again.id), account=card,
            )
        db.session.rollback()

        assert [row.estimated_amount for row in _income_rows()] == [
            Decimal("15.00"),
        ]

    def test_its_undo_takes_the_row_and_the_item_with_its_last_row(
        self, app, db, seed_user, card,
    ):
        """R-BAL27: the item goes with its last row, and the line is open again."""
        line = _money_in(seed_user, card, _CASH_BACK[0], "15.00")
        recorded = _recorded(seed_user, card, line)

        statement_match.release_match(
            recorded.match_id, seed_user["user"].id, card.id,
        )
        db.session.commit()

        assert _income_rows() == []
        assert held_cash_back_item(card.id) is None
        assert db.session.query(CardCashBackItem).count() == 0
        assert _balance(seed_user, card) == _OWED
        assert [one.line_id for one in review_set(
            a_scope(seed_user, card),
        ).unmatched] == [line.id]


class TestNoAnswerDivertsIt:
    """A stored answer for the cash back merchant is read for nothing."""

    @pytest.mark.parametrize("answer", ("income", "envelope"))
    def test_a_stored_answer_still_records_it_under_the_item(
        self, app, db, seed_user, card, answer,
    ):
        """An answer stored before the ruling: a refund or income no more."""
        a_rule(
            seed_user, _CASH_BACK[0], account=card,
            **(
                {"income_category_id": seed_user["categories"]["Salary"].id}
                if answer == "income"
                else {"template_id": a_transaction(
                    seed_user, name="Groceries", amount="200.00",
                    is_envelope=True,
                ).template_id}
            ),
        )
        line = _money_in(seed_user, card, _CASH_BACK[0], "15.00")

        assert an_answers(seed_user, card).pipeline_of(line) is (
            LinePipeline.INCOME
        )
        only = _one_card(seed_user, card)
        assert only.panel.add.act is AddAct.REDEMPTION
        assert only.panel.add.income_category is None
        recorded = _recorded(seed_user, card, line)

        row = db.session.get(Transaction, recorded.transaction_id)
        assert row.template_id == held_cash_back_item(card.id).id
        assert row.category_id is None

    def test_a_rule_named_deposit_on_a_card_stays_a_one_off(
        self, app, db, seed_user, card,
    ):
        """Another merchant's deposit a rule names a category for is no redemption."""
        category = seed_user["categories"]["Salary"]
        a_rule(seed_user, _STORE, account=card, income_category_id=category.id)
        line = _money_in(seed_user, card, _STORE, "35.00")

        assert _one_card(seed_user, card).panel.add.act is AddAct.CARD_CREDIT
        recorded = _recorded(seed_user, card, line)

        row = db.session.get(Transaction, recorded.transaction_id)
        assert row.category_id == category.id
        assert row.template.name == _STORE
        assert held_cash_back_item(card.id) is None

    def test_the_same_words_on_CHECKING_are_an_income_one_off(
        self, app, db, seed_user, card,  # pylint: disable=unused-argument
    ):
        """Only a card holds cash back: on checking the line is what it was."""
        checking = seed_user["account"]
        line = _money_in(seed_user, checking, _CASH_BACK[0], "15.00")

        assert _one_card(seed_user, checking).panel.add.act is AddAct.INCOME
        recorded = _recorded(seed_user, checking, line)

        row = db.session.get(Transaction, recorded.transaction_id)
        assert row.account_id == checking.id
        assert row.template.name == _CASH_BACK[0]
        assert row.estimated_amount is None
        assert db.session.query(CardCashBackItem).count() == 0


class TestTheRuleDoorTakesOnlyNever:
    """The merchants list asks nothing an answer could change."""

    @pytest.mark.parametrize(
        "answer", (RuleAnswer.INCOME_CATEGORY, RuleAnswer.ALWAYS_ASK),
    )
    def test_every_other_answer_is_refused(
        self, app, db, seed_user, card, answer,
    ):
        """Refused with the sentence that says why, and nothing stored."""
        _money_in(seed_user, card, _CASH_BACK[0], "15.00")
        fields = (
            {"income_category_id": seed_user["categories"]["Salary"].id}
            if answer is RuleAnswer.INCOME_CATEGORY else {}
        )

        stated = state_rules(
            (a_statement(
                seed_user, _CASH_BACK[0], answer, account=card, **fields,
            ),),
            seed_user["user"].id, card.id,
        )

        (refusal,) = stated.refused
        assert "calls CASH BACK cash back" in refusal
        assert "Cash back item" in refusal
        assert db.session.query(MerchantRule).count() == 0

    def test_never_is_taken_and_the_list_says_why(
        self, app, db, seed_user, card,
    ):
        """*Never a purchase* is stored; the row says it is all the merchant takes."""
        _money_in(seed_user, card, _CASH_BACK[0], "15.00")

        stated = state_rules(
            (a_statement(
                seed_user, _CASH_BACK[0], RuleAnswer.NEVER, account=card,
            ),),
            seed_user["user"].id, card.id,
        )
        db.session.commit()

        assert stated.refused == ()
        (entry,) = merchant_directory(seed_user["user"].id, card.id, {}).entries
        assert entry.summary.redeems_cash_back
        assert entry.summary.takes_only_never
        assert not entry.summary.pays_this_account


class TestTheReconcileCardNamesTheItem:
    """The ADD pane says what the row will be, under the item's own names."""

    def test_before_the_first_redemption_it_names_the_item_to_be_made(
        self, app, db, seed_user, card,
    ):
        """No item yet: the name the first redemption gives it, no category."""
        _money_in(seed_user, card, _CASH_BACK[0], "15.00")

        add = _one_card(seed_user, card).panel.add

        assert add.redeems_cash_back
        assert add.cash_back_item == CASH_BACK_ITEM_NAME
        assert add.income_category is None
        assert add.separate_words == "This is a separate redemption"
        assert db.session.query(TransactionTemplate).filter(
            TransactionTemplate.account_id == card.id,
        ).count() == 0

    def test_after_it_names_the_owners_name_and_category(
        self, app, db, seed_user, card,
    ):
        """Renamed and filed under a category, the next line's pane says so."""
        _recorded(
            seed_user, card, _money_in(seed_user, card, _CASH_BACK[0], "15.00"),
        )
        item = held_cash_back_item(card.id)
        category = seed_user["categories"]["Salary"]
        item.name = "Card rewards"
        item.category_id = category.id
        db.session.commit()
        _money_in(seed_user, card, _CASH_BACK[1], "25.00", offset=7)

        add = _one_card(seed_user, card).panel.add

        assert add.cash_back_item == "Card rewards"
        assert add.income_category == category.display_name
