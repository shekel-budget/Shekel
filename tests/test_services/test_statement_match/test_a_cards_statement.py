"""A credit card's statement: the money is the card's and the envelopes are Checking's.

task#5051 of ``bank_import:X-hf`` (card step#1242), closing
finding#1511.  A pass had ONE account for two facts -- whose statement this is, and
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
from app.models.transaction_template import TransactionTemplate
from app.services import balance_at
from app.services.balance_at import BalanceContext
from app.services.planned_and_spent import planned_and_spent
from app.services.statement_match import (
    NewEnvelope,
    PurchaseCreation,
    RuleAnswer,
    file_new_swipes,
    release_match,
    review_set,
    state_rules,
    RuleView,
)
from tests._empty import EMPTY_DICT, EMPTY_TUPLE
from tests._events import Plan, all_events, event, purchases_of
from tests._filed_lines import a_one_off_envelope, add_purchase
from tests._ledger_rows import a_transaction
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, a_rule, a_statement, an_import
from tests._test_helpers import a_later_period, create_account_of_type, restate_account_opening
from tests.test_services.test_statement_match._builders import the_accounts

#: What the Groceries envelope plans, and what the card is opened owing.
_BUDGET = Decimal("200.00")
_OWED = Decimal("-500.00")


@pytest.fixture(name="card")
def _card(seed_user):
    """The owner's one credit card, owing $500.00."""
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Everyday Card",
        anchor_balance=_OWED,
    )
    db.session.commit()
    return card


@pytest.fixture(name="savings")
def _savings(seed_user):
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
    created = add_purchase(
        seed_user, PurchaseCreation(line_id=line.id, **destination),
        account=account,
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


def _planned_on(bought):
    """Return the account the envelope of the purchase *bought* is planned on."""
    (share,) = bought.shares
    return db.session.get(Transaction, share.plan.id).account_id


def _left_in(envelope_id):
    """Return what the Groceries envelope has left, off the stored purchases."""
    db.session.expire_all()
    return planned_and_spent(
        db.session.get(Transaction, envelope_id), _BUDGET,
    ).left


class TestWhichAccountsAStatementBudgetsOn:
    """The rule the offers, the answers and a new envelope all read."""

    def test_checking_with_no_card_budgets_on_itself(self, seed_user):
        """The shape every statement had before a card's could come in."""
        accounts = the_accounts(seed_user)

        assert accounts.statement_id == seed_user["account"].id
        assert accounts.budget_ids == (seed_user["account"].id,)

    def test_checking_and_its_card_budget_together_from_either_statement(self, seed_user, card):
        """Checking FIRST from both: it is where a new envelope goes."""
        checking_id = seed_user["account"].id

        for account in (seed_user["account"], card):
            accounts = the_accounts(seed_user, account)
            assert accounts.statement_id == account.id
            assert accounts.budget_ids == (checking_id, card.id)
            assert accounts.new_envelope_id == checking_id

    @pytest.mark.usefixtures("card")
    def test_savings_budgets_on_itself_alone(self, seed_user, savings):
        """Outside checking and its cards, beside an owner who has a card."""
        accounts = the_accounts(seed_user, savings)

        assert accounts.budget_ids == (savings.id,)
        assert accounts.new_envelope_id == savings.id

    def test_an_archived_card_budgets_on_itself_alone(self, seed_user, card):
        """Never on Checking: the purchase door refuses an archived card there."""
        card.is_active = False
        db.session.commit()

        assert the_accounts(seed_user, card).budget_ids == (card.id,)


class TestAChargeIsFiledIntoAnEnvelopeOnChecking:
    """task#5051's worked example, and its undo."""

    def test_the_envelope_and_the_card_move_and_checking_does_not(self, seed_user, card):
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
        bought = event(created.entry_id)
        assert bought.side.account_id == card.id
        assert _planned_on(bought) == checking.id

        released = release_match(
            created.match_id, seed_user["user"].id, card.id,
        )
        db.session.commit()

        assert three() == (_BUDGET, _OWED, held)
        # The $40.00 the CARD stops recording, and the envelope stays: the owner
        # made it, not the act.
        assert released.removed_cash == Decimal("-40.00")
        assert released.removed_rows == 1

    def test_a_checking_line_goes_into_an_envelope_on_the_card(self, seed_user, card):
        """The other way round: one budget, whichever statement shows the money."""
        envelope = _groceries(seed_user, account=card)
        line = _charge(seed_user, seed_user["account"])

        created = _file(
            seed_user, seed_user["account"], line, transaction_id=envelope.id,
        )

        bought = event(created.entry_id)
        assert bought.side.account_id == seed_user["account"].id
        assert _planned_on(bought) == card.id

    def test_a_savings_envelope_is_not_offered_to_the_card(self, seed_user, card, savings):
        """Refused at the door with nothing written, as it is absent on screen."""
        elsewhere = _groceries(seed_user, account=savings)
        line = _charge(seed_user, card)

        assert a_scope(seed_user, card).destinations == EMPTY_TUPLE
        with pytest.raises(ValidationError, match="not one this purchase can"):
            _file(seed_user, card, line, transaction_id=elsewhere.id)
        assert not all_events()


class TestANewEnvelopeGoesOnChecking:
    """An envelope made for a card's line sits where the paycheck is planned."""

    def test_the_envelope_is_on_checking_and_its_purchase_on_the_card(self, seed_user, card):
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
        assert envelope.template.newest_account_id == seed_user["account"].id
        assert [one.side.account_id for one in purchases_of(envelope)] == [card.id]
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
        assert not all_events()
        return str(caught.value)

    def test_a_new_envelope_is_refused_naming_checking(self, seed_user, card, line):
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

    def test_a_one_off_envelope_placed_here_is_refused_the_same_way(self, seed_user, card):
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

    def test_an_envelope_checking_already_has_takes_the_charge(self, seed_user, card, line):
        """The remedy the refusal names: the money moved on the card."""
        envelope = _groceries(seed_user)

        _file(seed_user, card, line, transaction_id=envelope.id)

        assert _left_in(envelope.id) == Decimal("160.00")
        assert _balance(seed_user, card) == Decimal("-540.00")


class TestAnArchivedCardsStatementAddsNothing:
    """Its lines are kept, matched and undone; none becomes a purchase (step#5116)."""

    _SAID = (
        "'Everyday Card' is archived, so a purchase cannot be filed on it. "
        "Unarchive the account first."
    )

    @pytest.fixture(name="line")
    def _line(self, seed_user, card):
        """A charge on the card, whose merchant is filed in Groceries, and the card archived."""
        a_rule(
            seed_user, "Corner Market", account=card,
            template_id=_groceries(seed_user).template_id,
        )
        line = _charge(seed_user, card)
        card.is_active = False
        db.session.commit()
        return line

    def test_the_page_offers_no_add_and_says_the_account_is_archived(self, seed_user, card, line):
        """The answer does nothing here, and Match stays open: a row may explain the line."""
        review = review_set(a_scope(seed_user, card))

        (creatable,) = review.creatable
        assert creatable.line.line_id == line.id
        assert (creatable.withheld, creatable.placement) == (self._SAID, None)
        assert creatable.verdict is None
        assert file_new_swipes(
            a_scope(seed_user, card), line.sightings[0].import_id,
        ).filed_count == 0

    @pytest.mark.parametrize("where", ["checking", "the card", "a new envelope"])
    def test_the_door_refuses_it_wherever_it_would_go(self, seed_user, card, line, where):
        """In the page's words, with nothing written, an envelope of the card's own included."""
        destination = {
            "checking": lambda: {"transaction_id": _groceries(seed_user).id},
            "the card": lambda: {"transaction_id": _groceries(seed_user, account=card).id},
            "a new envelope": lambda: {"new_envelope": NewEnvelope(
                name="Corner Market",
                category_id=seed_user["categories"]["Groceries"].id,
            )},
        }[where]()
        db.session.commit()
        rows = db.session.query(Transaction).count()

        with pytest.raises(ValidationError) as caught:
            _file(seed_user, card, line, **destination)

        assert str(caught.value) == f"{self._SAID}  Nothing was changed."
        assert db.session.query(Transaction).count() == rows
        assert not all_events()

    def test_unarchived_it_is_filed_again(self, seed_user, card, line):
        """The remedy the sentence names."""
        card.is_active = True
        db.session.commit()

        (creatable,) = review_set(a_scope(seed_user, card)).creatable
        assert creatable.withheld is None
        _file(
            seed_user, card, line,
            transaction_id=creatable.placement.destination.transaction_id,
        )

        assert _balance(seed_user, card) == Decimal("-540.00")

    def test_a_match_made_before_is_still_undone(self, seed_user, card):
        """The $40.00 filed while the card was in use comes off it."""
        created = _file(
            seed_user, card, _charge(seed_user, card),
            transaction_id=_groceries(seed_user).id,
        )
        card.is_active = False
        db.session.commit()

        release_match(created.match_id, seed_user["user"].id, card.id)
        db.session.commit()

        assert _balance(seed_user, card) == _OWED


class TestACardsMerchantNamesAnEnvelopeOnChecking:
    """A standing answer on the card, which the old key could not store."""

    def test_the_answer_is_stored_and_files_the_next_import(self, seed_user, card):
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
        assert recorded.refused == EMPTY_TUPLE

        statement = an_import(seed_user, card)
        _charge(seed_user, card, statement=statement)
        filing = file_new_swipes(a_scope(seed_user, card), statement.id)
        db.session.commit()

        assert filing.filed_count == 1
        (bought,) = all_events()
        assert [share.plan for share in bought.shares] == [Plan(envelope.id)]
        assert bought.side.account_id == card.id

    def test_a_savings_envelope_is_refused_as_an_answer(self, seed_user, card, savings):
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

        assert recorded.stated == EMPTY_TUPLE
        assert len(recorded.refused) == 1
        assert "no recurring envelope for Corner Market" in recorded.refused[0]
        assert db.session.query(MerchantRule).count() == 0

    def test_a_new_envelope_answer_comes_to_name_a_definition_on_checking(self, seed_user, card):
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

    def test_an_archived_cards_answer_still_shows_the_envelopes_name(self, seed_user, card):
        """It can no longer be acted on, and says which envelope it named."""
        envelope = _groceries(seed_user)
        a_rule(
            seed_user, "Corner Market", template_id=envelope.template_id,
            account=card,
        )
        card.is_active = False
        db.session.commit()

        view = RuleView.build(the_accounts(seed_user, card))

        assert view.template_names == EMPTY_DICT
        assert view.label_for(envelope.template_id) == "Groceries"
