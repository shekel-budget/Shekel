"""A credit card's statement: the money is the card's and the envelopes are Checking's.

Plan task plan#5051 of ``bank_import:X-hf`` (card plan#1242), closing finding
plan#1511.  A pass had ONE account for two facts -- whose statement this is, and
where its spending is budgeted -- so a card's lines were offered envelopes ON
the card, where nobody plans a paycheck.  They are two now
(:class:`~app.services.statement_match._accounts.PassAccounts`), and every case
here has a card beside Checking, because with no card the two are one account
and either reading passes.

The figures are made up.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.exceptions import ValidationError
from app.extensions import db
from app.models.merchant_rule import MerchantRule
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.models.transaction_template import TransactionTemplate
from app.services import balance_at, statement_match
from app.services.balance_at import BalanceContext
from app.services.entry_service import compute_remaining
from app.services.statement_match import (
    MintedEnvelopes,
    NewEnvelope,
    PurchaseCreation,
    RuleAnswer,
    file_new_swipes,
    release_match,
    state_rules,
)
from app.services.statement_match._rules import RuleView
from tests._test_helpers import create_account_of_type, restate_account_opening
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_later_period,
    a_one_off_envelope,
    a_rule,
    a_scope,
    a_statement,
    a_transaction,
    an_answers,
    an_import,
    the_accounts,
)

#: What the Groceries envelope plans, and what the card is opened owing.
_BUDGET = Decimal("200.00")
_OWED = Decimal("-500.00")


@pytest.fixture(name="card")
def _card(app, db, seed_user):  # pylint: disable=unused-argument
    """The owner's one credit card, owing $500.00."""
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Everyday Card",
        anchor_balance=_OWED,
    )
    db.session.commit()
    return card


@pytest.fixture(name="savings")
def _savings(app, db, seed_user):  # pylint: disable=unused-argument
    """An account of the owner's outside checking and its cards."""
    savings = create_account_of_type(
        seed_user, db.session, "Savings", "Rainy Day",
        anchor_balance=Decimal("1000.00"),
    )
    db.session.commit()
    return savings


def _groceries(seed_user, **kwargs):
    """The recurring Groceries envelope, on Checking unless told otherwise."""
    return a_transaction(
        seed_user, name="Groceries", amount=str(_BUDGET), is_envelope=True,
        **kwargs,
    )


def _day(seed_user, offset=5):
    """Return a day *offset* days into the seeded paycheck."""
    return seed_user["bootstrap_period"].start_date + timedelta(days=offset)


def _charge(seed_user, account, *, statement=None, posted_on=None):
    """Stage and commit one $40.00 charge on *account*'s statement."""
    line = a_bank_line(
        seed_user, statement or an_import(seed_user, account),
        amount="-40.00", posted_on=posted_on or _day(seed_user),
        description="Corner Market", merchant="Corner Market",
    )
    db.session.commit()
    return line


def _file(seed_user, account, line, **destination):
    """Record *line* of *account*'s statement as a purchase, through the door."""
    created = statement_match.create_purchase_from_line(
        PurchaseCreation(line_id=line.id, **destination),
        a_scope(seed_user, account),
        MintedEnvelopes.none_yet(),
        an_answers(seed_user, account),
        applied_by_rule=False,
    )
    db.session.commit()
    return created


def _balance(seed_user, account):
    """Return what the books say *account* holds two days after the charge."""
    day = _day(seed_user, 7)
    return balance_at.balance_at(
        account,
        BalanceContext(
            user_id=seed_user["user"].id,
            scenario=seed_user["scenario"], as_of=day,
        ),
        day,
    )


def _left_in(envelope_id):
    """Return what the Groceries envelope has left, off the stored purchases."""
    db.session.expire_all()
    return compute_remaining(
        _BUDGET, db.session.get(Transaction, envelope_id).purchases,
    )


class TestWhichAccountsAStatementBudgetsOn:
    """The rule the offers, the answers and a new envelope all read."""

    def test_checking_with_no_card_budgets_on_itself(self, app, db, seed_user):
        """The shape every statement had before a card's could come in."""
        accounts = the_accounts(seed_user)

        assert accounts.statement_id == seed_user["account"].id
        assert accounts.budget_ids == (seed_user["account"].id,)

    def test_checking_and_its_card_budget_together_from_either_statement(
        self, app, db, seed_user, card,
    ):
        """Checking FIRST from both: it is where a new envelope goes."""
        checking_id = seed_user["account"].id

        for account in (seed_user["account"], card):
            accounts = the_accounts(seed_user, account)
            assert accounts.statement_id == account.id
            assert accounts.budget_ids == (checking_id, card.id)
            assert accounts.new_envelope_id == checking_id

    def test_savings_budgets_on_itself_alone(
        self, app, db, seed_user, card, savings,
    ):
        """Outside checking and its cards, beside an owner who has a card."""
        accounts = the_accounts(seed_user, savings)

        assert accounts.budget_ids == (savings.id,)
        assert accounts.new_envelope_id == savings.id

    def test_an_ARCHIVED_card_budgets_on_itself_alone(
        self, app, db, seed_user, card,
    ):
        """Never on Checking: the purchase door refuses an archived card there."""
        card.is_active = False
        db.session.commit()

        assert the_accounts(seed_user, card).budget_ids == (card.id,)


class TestAChargeIsFiledIntoAnEnvelopeOnChecking:
    """plan#5051's worked example, and its undo."""

    def test_the_envelope_and_the_card_move_and_checking_does_not(
        self, app, db, seed_user, card,
    ):
        """$40.00: the envelope 200 -> 160, the card -500 -> -540, Checking still.

        Three figures before, after and after the undo, because the two wrong
        answers each get two of them right: a purchase on CHECKING moves the
        envelope too, and one in an envelope on the CARD moves the card too.
        """
        checking = seed_user["account"]
        envelope = _groceries(seed_user)
        envelope_id = envelope.id
        line = _charge(seed_user, card)

        def three():
            return (
                _left_in(envelope_id), _balance(seed_user, card),
                _balance(seed_user, checking),
            )

        held = _balance(seed_user, checking)
        assert three() == (_BUDGET, _OWED, held)

        created = _file(seed_user, card, line, transaction_id=envelope_id)

        assert three() == (Decimal("160.00"), Decimal("-540.00"), held)
        entry = db.session.get(TransactionEntry, created.entry_id)
        assert entry.account_id == card.id
        assert entry.transaction.account_id == checking.id

        released = release_match(
            created.match_id, seed_user["user"].id, card.id,
        )
        db.session.commit()

        assert three() == (_BUDGET, _OWED, held)
        # The $40.00 the CARD stops recording, and the envelope stays: the owner
        # made it, not the act.
        assert released.removed_cash == Decimal("-40.00")
        assert released.removed_rows == 1

    def test_a_CHECKING_line_goes_into_an_envelope_on_the_card(
        self, app, db, seed_user, card,
    ):
        """The other way round: one budget, whichever statement shows the money."""
        envelope = _groceries(seed_user, account=card)
        line = _charge(seed_user, seed_user["account"])

        created = _file(
            seed_user, seed_user["account"], line, transaction_id=envelope.id,
        )

        entry = db.session.get(TransactionEntry, created.entry_id)
        assert entry.account_id == seed_user["account"].id
        assert entry.transaction.account_id == card.id

    def test_a_SAVINGS_envelope_is_not_offered_to_the_card(
        self, app, db, seed_user, card, savings,
    ):
        """Refused at the door with nothing written, as it is absent on screen."""
        elsewhere = _groceries(seed_user, account=savings)
        line = _charge(seed_user, card)

        assert a_scope(seed_user, card).destinations == ()
        with pytest.raises(ValidationError, match="not one this purchase can"):
            _file(seed_user, card, line, transaction_id=elsewhere.id)
        assert db.session.query(TransactionEntry).count() == 0


class TestANewEnvelopeGoesOnChecking:
    """An envelope made for a card's line sits where the paycheck is planned."""

    def test_the_envelope_is_on_checking_and_its_purchase_on_the_card(
        self, app, db, seed_user, card,
    ):
        """...and the undo takes back BOTH.

        The undo reads the envelope through the creation's relationship.  Joined
        with the statement's account, as it was, a Checking envelope loads as
        ``None`` there, which the undo reads as *already gone*: it would take
        the purchase and leave an empty envelope standing, saying nothing.
        """
        line = _charge(seed_user, card)

        created = _file(
            seed_user, card, line,
            new_envelope=NewEnvelope(
                name="Corner Market",
                category_id=seed_user["categories"]["Groceries"].id,
            ),
        )

        envelope = db.session.get(Transaction, created.transaction_id)
        assert created.envelope_created is True
        assert envelope.account_id == seed_user["account"].id
        assert envelope.template.account_id == seed_user["account"].id
        assert [entry.account_id for entry in envelope.purchases] == [card.id]
        assert _balance(seed_user, card) == Decimal("-540.00")
        template_id = envelope.template_id

        released = release_match(
            created.match_id, seed_user["user"].id, card.id,
        )
        db.session.commit()

        assert released.removed_rows == 2
        assert released.kept_containers == 0
        assert db.session.get(Transaction, created.transaction_id) is None
        assert db.session.get(TransactionTemplate, template_id) is None
        assert _balance(seed_user, card) == _OWED


class TestCheckingOpensItsBooksAfterTheCharge:
    """The card's books hold the charge and Checking's cannot hold its envelope.

    An envelope made for a line closes on the line's day, and Checking may not
    close a row on or before the day its books open.
    """

    @pytest.fixture(name="line")
    def _line(self, seed_user, card):
        """A charge the day before Checking's books open."""
        line = _charge(seed_user, card)
        restate_account_opening(
            db.session, seed_user["account"], _day(seed_user, 6),
        )
        db.session.commit()
        return line

    def _refused(self, seed_user, card, line, **destination):
        """Try *destination*, and return what the owner is told."""
        rows = db.session.query(Transaction).count()
        definitions = db.session.query(TransactionTemplate).count()
        with pytest.raises(ValidationError) as caught:
            _file(seed_user, card, line, **destination)
        # Read with NO rollback: nothing was written for one to take back.
        assert db.session.query(Transaction).count() == rows
        assert db.session.query(TransactionTemplate).count() == definitions
        assert db.session.query(TransactionEntry).count() == 0
        return str(caught.value)

    def test_a_NEW_envelope_is_refused_naming_checking(
        self, app, db, seed_user, card, line,
    ):
        """Not "this account", which on the card's page reads as the card."""
        told = self._refused(
            seed_user, card, line,
            new_envelope=NewEnvelope(
                name="Corner Market",
                category_id=seed_user["categories"]["Groceries"].id,
            ),
        )

        opens = _day(seed_user, 6).isoformat()
        assert f"would go on Checking, whose books open on {opens}" in told

    def test_a_one_off_envelope_PLACED_here_is_refused_the_same_way(
        self, app, db, seed_user, card,
    ):
        """The other arm that puts a row down, in a paycheck holding none."""
        one_off = a_one_off_envelope(seed_user, name="Corner Market")
        later = a_later_period(seed_user).start_date
        line = _charge(seed_user, card, posted_on=later)
        restate_account_opening(
            db.session, seed_user["account"], later + timedelta(days=1),
        )
        db.session.commit()

        told = self._refused(
            seed_user, card, line, template_id=one_off.template_id,
        )

        assert "would go on Checking, whose books open on" in told

    def test_an_envelope_checking_ALREADY_HAS_takes_the_charge(
        self, app, db, seed_user, card, line,
    ):
        """The remedy the refusal names: the money moved on the card."""
        envelope = _groceries(seed_user)

        _file(seed_user, card, line, transaction_id=envelope.id)

        assert _left_in(envelope.id) == Decimal("160.00")
        assert _balance(seed_user, card) == Decimal("-540.00")


class TestACardsMerchantNamesAnEnvelopeOnChecking:
    """A standing answer on the card, which the old key could not store."""

    def test_the_answer_is_stored_and_files_the_next_import(
        self, app, db, seed_user, card,
    ):
        """Stated through the door, then applied by an import with no press."""
        envelope = _groceries(seed_user)
        db.session.commit()

        recorded = state_rules(
            (a_statement(
                seed_user, "Corner Market", RuleAnswer.TEMPLATE,
                account=card, template_id=envelope.template_id,
            ),),
            seed_user["user"].id, card.id,
        )
        db.session.commit()
        assert recorded.refused == ()

        statement = an_import(seed_user, card)
        _charge(seed_user, card, statement=statement)
        filing = file_new_swipes(a_scope(seed_user, card), statement.id)
        db.session.commit()

        assert filing.filed_count == 1
        entry = db.session.query(TransactionEntry).one()
        assert entry.transaction_id == envelope.id
        assert entry.account_id == card.id

    def test_a_SAVINGS_envelope_is_refused_as_an_answer(
        self, app, db, seed_user, card, savings,
    ):
        """The owner's own, so the key takes it and only the door refuses it."""
        elsewhere = _groceries(seed_user, account=savings)
        db.session.commit()

        recorded = state_rules(
            (a_statement(
                seed_user, "Corner Market", RuleAnswer.TEMPLATE,
                account=card, template_id=elsewhere.template_id,
            ),),
            seed_user["user"].id, card.id,
        )

        assert recorded.stated == ()
        assert len(recorded.refused) == 1
        assert "no recurring envelope for Corner Market" in recorded.refused[0]
        assert db.session.query(MerchantRule).count() == 0

    def test_a_NEW_ENVELOPE_answer_comes_to_name_a_definition_on_checking(
        self, app, db, seed_user, card,
    ):
        """...and its undo puts the answer back as it was stated.

        The act rewrites the card's answer to NAME the definition it made, on
        Checking: the write ``fk_merchant_rules_template_account`` refused,
        which would have failed the whole press.
        """
        category = seed_user["categories"]["Groceries"].id
        a_rule(
            seed_user, "Corner Market", envelope_name="Corner Market",
            category_id=category, account=card,
        )
        line = _charge(seed_user, card)

        created = _file(
            seed_user, card, line,
            new_envelope=NewEnvelope(name="Corner Market", category_id=category),
        )

        rule = db.session.query(MerchantRule).one()
        assert (rule.account_id, rule.template_id, rule.envelope_name) == (
            card.id, created.template_id, None,
        )

        release_match(created.match_id, seed_user["user"].id, card.id)
        db.session.commit()

        rule = db.session.query(MerchantRule).one()
        assert (rule.template_id, rule.envelope_name, rule.category_id) == (
            None, "Corner Market", category,
        )

    def test_an_archived_cards_answer_still_shows_the_envelopes_NAME(
        self, app, db, seed_user, card,
    ):
        """It can no longer be acted on, and says which envelope it named."""
        envelope = _groceries(seed_user)
        a_rule(
            seed_user, "Corner Market", template_id=envelope.template_id,
            account=card,
        )
        card.is_active = False
        db.session.commit()

        view = RuleView.build(the_accounts(seed_user, card))

        assert view.template_names == {}
        assert view.label_for(envelope.template_id) == "Groceries"
