"""Cash back a card takes back is an entry above zero under its Cash back item.

step#1038, task#5679, finding#5659.  A line the card's own statement calls cash
back that takes money OUT of the card undoes a redemption: the card owes that
much more and its cash back holds that much more.  So it is recorded where a
redemption is, by the same door, with the sign its figure already carries, and
is never offered as a purchase in an envelope.

No real file holds one, so the figures are made up; the cash back names are the
bank's own words.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.enums import StatementSourceEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.services import balance_at, statement_match
from app.services.balance_at import BalanceContext
from app.services.card_cash_back import held_cash_back_item
from app.services.statement_match import (
    IncomeCreation,
    PurchaseCreation,
    file_new_swipes,
    review_set,
)
from app.services.statement_match._card_sections import to_explain_sections
from app.services.statement_match._panel import AddAct
from app.services.statement_match._receipt_sentences import income_summary
from app.services.statement_match._rules import LinePipeline
from app.utils.dates import display_today
from tests._test_helpers import add_entry, create_account_of_type
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_rule,
    a_scope,
    a_transaction,
    add_income,
    add_purchase,
    an_answers,
    an_import,
)

#: Capital One's two names for cash back, off the real files.
_CASH_BACK = ("CASH BACK", "CREDIT-CASH BACK REWARD")

#: What the card is opened owing.
_OWED = Decimal("-800.00")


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


def _import(seed_user, account, *lines):
    """Stage and commit one card OFX on *account* holding *lines*.

    Args:
        seed_user: The seeded user bundle.
        account: Whose statement it is.
        *lines: ``(merchant, amount, posted_on)`` each, *amount* signed as the
            bank signs it: below zero takes money out of the card.

    Returns:
        The import and its lines, in the order given.
    """
    statement = an_import(
        seed_user, account, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
    )
    staged = [
        a_bank_line(
            seed_user, statement, amount=amount, posted_on=posted_on,
            description=merchant, merchant=merchant,
        )
        for merchant, amount, posted_on in lines
    ]
    db.session.commit()
    return statement, staged


def _file(seed_user, account, statement):
    """Run the import's filing for *statement*, as the import route does."""
    filing = file_new_swipes(a_scope(seed_user, account), statement.id)
    db.session.commit()
    return filing


def _balance(seed_user, account):
    """Return what the books say *account* holds four days after the line."""
    day = _day(seed_user, 9)
    return balance_at.balance_at(
        account,
        BalanceContext(
            user_id=seed_user["user"].id,
            scenario=seed_user["scenario"], as_of=day,
        ),
        day,
    )


def _entries():
    """Return every movement and purchase the app holds, by id."""
    return db.session.query(TransactionEntry).order_by(TransactionEntry.id).all()


def _one_card(seed_user, account):
    """Return the inbox's only card, as the Reconcile page builds it."""
    (section,) = to_explain_sections(review_set(a_scope(seed_user, account)))
    (only,) = section.cards
    return only


class TestTheImportRecordsItWithNoPress:
    """The door that records cash back coming in, the other way."""

    @pytest.mark.parametrize("name", _CASH_BACK)
    def test_it_is_an_entry_above_zero_under_the_item(
        self, app, db, seed_user, card, name,
    ):
        """$25.00 taken back with nothing else on the card: it owes $825.00."""
        statement, (line,) = _import(
            seed_user, card, (name, "-25.00", _day(seed_user)),
        )

        filing = _file(seed_user, card, statement)

        assert filing.withheld == ()
        assert filing.outcome.refused == ()
        assert (
            filing.outcome.recorded_count, filing.outcome.deposited_count,
            filing.outcome.redeemed_count,
        ) == (0, 0, 1)
        assert filing.redeemed_total == Decimal("-25.00")
        (entry,) = _entries()
        assert entry.transaction.template_id == held_cash_back_item(card.id).id
        assert entry.account_id == card.id
        # Spending under a spending row: above zero, where a redemption is below.
        assert entry.amount == Decimal("25.00")
        assert entry.purchased_on == entry.settled_on == line.posted_on
        # -800.00 - 25.00 = -825.00.
        assert _balance(seed_user, card) == Decimal("-825.00")
        assert review_set(a_scope(seed_user, card)).unmatched == ()

    def test_a_redemption_and_the_line_that_undoes_it_come_to_nothing(
        self, app, db, seed_user, card,
    ):
        """$25.00 in and $25.00 out: one row holding both, and $800.00 owed."""
        statement, _ = _import(
            seed_user, card,
            (_CASH_BACK[0], "25.00", _day(seed_user)),
            (_CASH_BACK[0], "-25.00", _day(seed_user, 7)),
        )

        filing = _file(seed_user, card, statement)

        assert filing.outcome.redeemed_count == 2
        assert filing.redeemed_total == Decimal("0.00")
        (row,) = db.session.query(Transaction).all()
        assert [entry.amount for entry in row.entries] == [
            Decimal("-25.00"), Decimal("25.00"),
        ]
        assert _balance(seed_user, card) == _OWED

    def test_its_undo_leaves_the_redemption_standing(
        self, app, db, seed_user, card,
    ):
        """Only the take-back undone: $775.00 owed, and its line open again."""
        statement, (_, taken) = _import(
            seed_user, card,
            (_CASH_BACK[0], "25.00", _day(seed_user)),
            (_CASH_BACK[0], "-25.00", _day(seed_user, 7)),
        )
        filing = _file(seed_user, card, statement)
        act = next(
            item for item in statement_match.import_filed_acts(
                seed_user["user"].id, card.id,
            )
            if item.amount == Decimal("-25.00")
        )

        statement_match.release_match(act.match_id, seed_user["user"].id, card.id)
        db.session.commit()

        assert filing.outcome.redeemed_count == 2
        assert [entry.amount for entry in _entries()] == [Decimal("-25.00")]
        # -800.00 + 25.00 = -775.00.
        assert _balance(seed_user, card) == Decimal("-775.00")
        assert [one.line_id for one in review_set(
            a_scope(seed_user, card),
        ).unmatched] == [taken.id]

    def test_a_purchase_written_by_hand_near_it_holds_it_back(
        self, app, db, seed_user, card,
    ):
        """The owner may have written it down already: it waits, and says why."""
        envelope = a_transaction(
            seed_user, name="Groceries", amount="200.00", is_envelope=True,
            account=card,
        )
        add_entry(
            db.session, seed_user, envelope, Decimal("26.00"), _day(seed_user),
        )
        db.session.commit()
        statement, _ = _import(
            seed_user, card, (_CASH_BACK[0], "-25.00", _day(seed_user)),
        )

        filing = _file(seed_user, card, statement)

        assert filing.outcome.redeemed_count == 0
        (held,) = filing.withheld
        assert held.reason.startswith(
            "This card's statement calls this cash back, and your records "
            "already hold $26.00 leaving",
        )
        assert [entry.amount for entry in _entries()] == [Decimal("26.00")]

    def test_a_day_that_has_not_come_says_the_money_is_leaving(
        self, app, db, seed_user, card,
    ):
        """The door's own refusal, naming the way the money goes."""
        ahead = display_today() + timedelta(days=7)
        statement, _ = _import(seed_user, card, (_CASH_BACK[0], "-25.00", ahead))

        (held,) = _file(seed_user, card, statement).withheld

        assert held.reason.startswith(
            f"Your bank dates this as leaving on {ahead}, which has not "
            f"happened yet.",
        )
        assert _entries() == []


class TestNothingOffersItAsAPurchase:
    """Reconcile's card, the stored answers, and the purchase door itself."""

    @pytest.mark.parametrize("answer", (None, "envelope", "never"))
    def test_no_answer_makes_it_one(self, app, db, seed_user, card, answer):
        """Unanswered, filed in an envelope or *never a purchase*: cash back."""
        if answer == "envelope":
            a_rule(
                seed_user, _CASH_BACK[0], account=card,
                template_id=a_transaction(
                    seed_user, name="Groceries", amount="200.00",
                    is_envelope=True,
                ).template_id,
            )
        elif answer == "never":
            a_rule(seed_user, _CASH_BACK[0], account=card)
        _, (line,) = _import(
            seed_user, card, (_CASH_BACK[0], "-25.00", _day(seed_user)),
        )

        assert an_answers(seed_user, card).pipeline_of(line) is (
            LinePipeline.INCOME
        )
        add = _one_card(seed_user, card).panel.add
        assert add.act is AddAct.CASH_BACK_TAKEN_BACK
        assert (add.takes_back_cash_back, add.redeems_cash_back) == (True, False)
        assert add.cash_back_item == "Cash back"
        assert add.separate_words == (
            "This is separate cash back the card took back"
        )

    def test_the_purchase_door_refuses_it_and_says_what_it_is(
        self, app, db, seed_user, card,
    ):
        """A crafted or stale press: no purchase, and no word of money coming in."""
        envelope = a_transaction(
            seed_user, name="Groceries", amount="200.00", is_envelope=True,
        )
        _, (line,) = _import(
            seed_user, card, (_CASH_BACK[0], "-25.00", _day(seed_user)),
        )

        with pytest.raises(ValidationError) as refused:
            add_purchase(
                seed_user,
                PurchaseCreation(line_id=line.id, transaction_id=envelope.id),
                account=card,
            )

        assert str(refused.value) == (
            "This card's statement calls that line cash back, so it is not a "
            "refund or a purchase: it is recorded under the card's Cash back "
            "item. Nothing was changed."
        )
        assert _entries() == []

    def test_the_same_words_on_CHECKING_are_an_ordinary_outflow(
        self, app, db, seed_user, card,  # pylint: disable=unused-argument
    ):
        """Only a card holds cash back."""
        checking = seed_user["account"]
        _, (line,) = _import(
            seed_user, checking, (_CASH_BACK[0], "-25.00", _day(seed_user)),
        )

        assert an_answers(seed_user, checking).pipeline_of(line) is (
            LinePipeline.PURCHASE
        )
        assert _one_card(seed_user, checking).panel.add.act is AddAct.PURCHASE


class TestTheReceiptSaysWhichWayItWent:
    """One sentence for the act, on the bank's own direction."""

    def test_the_act_reads_as_money_the_bank_took(
        self, app, db, seed_user, card,
    ):
        """No minus sign and no *paid in*: the card took the cash back back."""
        _, (line,) = _import(
            seed_user, card, (_CASH_BACK[0], "-25.00", _day(seed_user)),
        )

        recorded = add_income(
            seed_user, IncomeCreation(line_id=line.id), account=card,
        )

        assert recorded.amount == Decimal("-25.00")
        assert income_summary(recorded) == (
            f"Recorded $25.00 your bank took on {line.posted_on} as cash back "
            f"this card took back, under its Cash back item, with no category "
            f"yet."
        )
