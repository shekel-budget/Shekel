"""A credit card's statement: the money is the card's and the envelopes are the owner's.

task#5051 of ``bank_import:X-hf`` (card step#1242), closing
finding#1511.  A pass had ONE account for two facts -- whose statement this is, and
whose envelopes its lines go in -- so a card's lines were offered envelopes ON
the card, where nobody plans a paycheck.  They are two now
(:class:`~app.services.statement_match._accounts.PassAccounts`), and every case
here has a card beside Checking, because with no card the two are one account
and either reading passes.

**Which envelopes, and where a new one goes, are two recorded Decisions of
2026-12-29** (step#5116): any envelope on an active account, from the statement of
any active account that holds cash and of any active card; and on the account the
money leaves, which for a card is the one that pays it.  Until then both were read
off the account Settings says the grid opens on, and a savings envelope was held
back from the card.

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
from app.services.card_payoff import card_payment_on
from app.services.definition_accounts import (
    NO_GOALS,
    MoneyAccounts,
    accounts_of,
    moved,
    write_accounts,
)
from app.services.statement_match import (
    NewEnvelope,
    PlacementKind,
    PurchaseCreation,
    RuleAnswer,
    file_new_swipes,
    release_match,
    review_set,
    state_rules,
    RuleView,
)
from app.services.statement_match._words import text_of
from tests._cards import give_it_its_payment
from tests._empty import EMPTY_DICT, EMPTY_LIST, EMPTY_TUPLE
from tests._events import Plan, all_events, event, purchases_of
from tests._filed_lines import a_one_off_envelope, add_purchase
from tests._ledger_rows import a_transaction
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, a_rule, a_statement, an_import
from tests._test_helpers import (
    a_later_period,
    create_account_of_type,
    last_covered_day,
    money_of,
    restate_account_opening,
    set_default_grid_account,
)
from tests.test_services.test_statement_match._builders import the_accounts
from tests.test_services.test_statement_match._the_page import only_line

#: What the Groceries envelope plans, and what the card is opened owing.
_BUDGET = Decimal("200.00")
_OWED = Decimal("-500.00")


@pytest.fixture(name="card")
def _card(seed_user):
    """The owner's one credit card, owing $500.00, paid from Checking after this paycheck."""
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Everyday Card",
        anchor_balance=_OWED,
    )
    give_it_its_payment(
        card, seed_user["account"],
        since=last_covered_day(seed_user["bootstrap_period"]) + timedelta(days=1),
    )
    db.session.commit()
    return card


@pytest.fixture(name="savings")
def _savings(seed_user):
    """A savings account of the owner's, holding $1,000.00."""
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


def _stated(seed_user, account, envelope):
    """Say *account*'s Corner Market goes in *envelope*, through the door; committed."""
    recorded = state_rules(
        (a_statement(
            seed_user, "Corner Market", RuleAnswer.TEMPLATE,
            account=account, template_id=envelope.template_id,
        ),),
        seed_user["user"].id, account.id,
    )
    db.session.commit()
    return recorded


def _balance(seed_user, account, day=None):
    """Return what the books say *account* holds on *day*, or two days after the charge."""
    day = day or _day(seed_user, 7)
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
    return money_of(db.session.get(Transaction, envelope_id)).left


def _a_new_envelope(seed_user, name="Corner Market"):
    """The destination naming a new envelope called *name*, in Groceries."""
    return {"new_envelope": NewEnvelope(
        name=name, category_id=seed_user["categories"]["Groceries"].id,
    )}


class TestWhoseEnvelopesAStatementsLinesMayGoIn:
    """The rule the offers, the answers and a new envelope all read."""

    def test_checking_with_no_card_uses_its_own(self, seed_user):
        """The shape every statement had before a card's could come in."""
        accounts = the_accounts(seed_user)

        assert accounts.statement_id == seed_user["account"].id
        assert accounts.envelope_account_ids == (seed_user["account"].id,)
        assert accounts.new_envelope_id == seed_user["account"].id

    def test_checking_the_card_and_savings_use_each_others(self, seed_user, card, savings):
        """All three from each statement, its own first; a new one where the money leaves."""
        checking = seed_user["account"]

        for account, pays in ((checking, checking), (card, checking), (savings, savings)):
            accounts = the_accounts(seed_user, account)
            assert accounts.statement_id == accounts.envelope_account_ids[0] == account.id
            assert sorted(accounts.envelope_account_ids) == sorted(
                (checking.id, card.id, savings.id),
            )
            assert accounts.new_envelope_id == pays.id

    @pytest.mark.usefixtures("card")
    def test_a_401k_uses_its_own_alone(self, seed_user):
        """A purchase by hand on one is refused under any row but its own (ruling#3227)."""
        retirement = create_account_of_type(seed_user, db.session, "401(k)", "Work Plan")
        db.session.commit()

        accounts = the_accounts(seed_user, retirement)

        assert accounts.envelope_account_ids == (retirement.id,)
        assert accounts.new_envelope_id == retirement.id

    def test_an_archived_card_uses_its_own_alone(self, seed_user, card):
        """Never Checking's: the purchase door refuses an archived card there."""
        card.is_active = False
        db.session.commit()

        assert the_accounts(seed_user, card).envelope_account_ids == (card.id,)

    def test_an_archived_accounts_envelopes_are_offered_to_no_other(
        self, seed_user, card, savings,
    ):
        """Savings archived: its envelope is not on the card's page, nor an answer there."""
        elsewhere = _groceries(seed_user, account=savings)
        savings.is_active = False
        db.session.commit()

        assert savings.id not in the_accounts(seed_user, card).envelope_account_ids
        assert a_scope(seed_user, card).destinations == EMPTY_TUPLE
        assert _stated(seed_user, card, elsewhere).stated == EMPTY_TUPLE

    @pytest.mark.parametrize(
        "opens_on", ["Auto", "the card", "Savings", "a second checking"],
    )
    def test_the_account_the_grid_opens_on_decides_none_of_it(
        self, seed_user, card, savings, opens_on,
    ):
        """The card's own table: Settings names each account in turn, and nothing moves.

        The merchant's answer names Groceries on Checking and files the first $40.00 there,
        and a new envelope for the second goes on Checking, which pays the card.  Named the
        card, or Savings, the first was in no envelope and the second went on that account.
        """
        chosen = {
            "Auto": None, "the card": card, "Savings": savings,
            "a second checking": create_account_of_type(
                seed_user, db.session, "Checking", "Second Checking",
            ),
        }[opens_on]
        envelope = _groceries(seed_user)
        a_rule(
            seed_user, "Corner Market", account=card, template_id=envelope.template_id,
        )
        if chosen is not None:
            set_default_grid_account(db.session, seed_user["user"].id, chosen.id)
        first = _charge(seed_user, card)
        second = _charge(seed_user, card, posted_on=_day(seed_user, 6))

        placed = {
            one.line.line_id: one.placement.destination.transaction_id
            for one in review_set(a_scope(seed_user, card)).creatable
        }
        assert placed == {first.id: envelope.id, second.id: envelope.id}
        _file(seed_user, card, first, transaction_id=envelope.id)
        created = _file(seed_user, card, second, **_a_new_envelope(seed_user))

        assert _left_in(envelope.id) == Decimal("160.00")
        assert _balance(seed_user, card) == Decimal("-580.00")
        made = db.session.get(Transaction, created.transaction_id)
        assert made.account_id == seed_user["account"].id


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
        assert len(released.removed) == 1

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

    def test_a_charge_goes_into_an_envelope_on_savings(self, seed_user, card, savings):
        """The first Decision's own case: $200.00 on Savings, and a $40.00 charge in it.

        The envelope 200 -> 160 and the card -500 -> -540.  Neither cash account moves: paying
        the card is what takes the $40.00, from Checking.
        """
        vacation = _groceries(seed_user, account=savings)
        line = _charge(seed_user, card)
        cash = [_balance(seed_user, one) for one in (seed_user["account"], savings)]

        (offered,) = a_scope(seed_user, card).destinations
        assert offered.transaction_id == vacation.id
        created = _file(seed_user, card, line, transaction_id=vacation.id)

        assert _left_in(vacation.id) == Decimal("160.00")
        assert _balance(seed_user, card) == Decimal("-540.00")
        assert [_balance(seed_user, one) for one in (seed_user["account"], savings)] == cash
        assert _planned_on(event(created.entry_id)) == savings.id


class TestANewEnvelopeGoesOnTheAccountThatPaysTheCard:
    """An envelope made for a card's line sits where its money will leave."""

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

        assert len(released.removed) == 2
        assert released.stays == EMPTY_TUPLE
        assert db.session.get(Transaction, created.transaction_id) is None
        assert db.session.get(TransactionTemplate, template_id) is None
        assert _balance(seed_user, card) == _OWED

    @pytest.mark.parametrize("from_day", [None, 10])
    def test_paid_from_savings_it_goes_on_savings(self, seed_user, card, savings, from_day):
        """The payment moved to Savings, for good or from five days after the charge.

        The newest payer both times (the second Decision): the merchant's answer comes to
        name the envelope for every later paycheck, which Checking no longer pays for.
        """
        payment = card_payment_on(card.id).template
        write_accounts(payment, moved(
            accounts_of(payment),
            MoneyAccounts(
                account_id=None, from_account_id=savings.id, to_account_id=card.id,
            ),
            None if from_day is None else _day(seed_user, from_day),
        ), NO_GOALS)
        line = _charge(seed_user, card)

        created = _file(seed_user, card, line, **_a_new_envelope(seed_user))

        assert db.session.get(
            Transaction, created.transaction_id,
        ).account_id == savings.id
        assert _balance(seed_user, card) == Decimal("-540.00")

    def test_a_card_with_no_payment_is_named_and_never_guessed_for(self, seed_user):
        """No door makes one.  A charge goes in an envelope that is there; a new one is refused.

        By an error that names the card, which its page raises too where an answer makes one.
        """
        spare = create_account_of_type(seed_user, db.session, "Credit Card", "Spare Card")
        envelope = _groceries(seed_user)
        kept = _charge(seed_user, spare)
        other = _charge(seed_user, spare, posted_on=_day(seed_user, 6))

        _file(seed_user, spare, kept, transaction_id=envelope.id)
        with pytest.raises(RuntimeError, match=r"'Spare Card'\) has no payment"):
            _file(seed_user, spare, other, **_a_new_envelope(seed_user))

        assert [one.account_id for one in db.session.query(Transaction)] == [
            seed_user["account"].id,
        ]


class TestCheckingOpensItsBooksAfterTheCharge:
    """The card's books hold the charge and Checking's cannot hold its envelope.

    An envelope made for a line closes on the line's day, and Checking may not
    close a row on or before the day its books open.  The page says so where a
    merchant's answer would make one (step#5116, a recorded Decision of
    2026-12-29); until then it drew an OK that every press refused.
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

    @pytest.mark.parametrize(("opens_after", "listed"), [
        (-1, ["Weekly Shop"]), (0, EMPTY_LIST),
    ])
    def test_another_envelope_lists_it_only_where_it_could_be_put(
        self, seed_user, card, opens_after, listed,
    ):
        """One he could not put there is not offered: no press of it would be taken."""
        a_one_off_envelope(seed_user, name="Weekly Shop")
        later = a_later_period(seed_user).start_date + timedelta(days=2)
        _charge(seed_user, card, posted_on=later)
        restate_account_opening(
            db.session, seed_user["account"], later + timedelta(days=opens_after),
        )
        db.session.commit()

        adding = only_line(seed_user, card).choices.adding

        assert [one.name for one in adding.elsewhere] == listed

    def _drawn(self, seed_user, card):
        """The one line on the card's Reconcile page, and what its answer comes to."""
        drawn = only_line(seed_user, card)
        return drawn, drawn.choices.adding.tab.placement

    def test_an_answer_that_would_make_a_new_one_says_so_and_has_no_yes(
        self, seed_user, card, line,
    ):
        """The page draws the door's own sentence, before any press."""
        category = seed_user["categories"]["Groceries"].id
        a_rule(
            seed_user, "Corner Market", envelope_name="Weekly Shop",
            category_id=category, account=card,
        )
        db.session.commit()

        drawn, placement = self._drawn(seed_user, card)

        assert placement.kind is PlacementKind.UNRESOLVED
        assert drawn.suggested_add is None
        told = self._refused(
            seed_user, card, line,
            new_envelope=NewEnvelope(name="Weekly Shop", category_id=category),
        )
        assert drawn.choices.reasons == (
            "You file Corner Market in Weekly Shop, and this pay period has none "
            f"yet.  {told.removesuffix('  Nothing was changed.')}",
        )

    @pytest.mark.parametrize(("opens_after", "placed"), [
        (-1, PlacementKind.PLACE), (0, PlacementKind.UNRESOLVED),
        (1, PlacementKind.UNRESOLVED),
    ])
    def test_an_answer_that_would_place_one_here_is_asked_the_same(
        self, seed_user, card, opens_after, placed,
    ):
        """Open the day before the line it is offered; on the line's own day it is not.

        An opening balance is the close of its day, so a row may close only on a later one.
        """
        one_off = a_one_off_envelope(seed_user, name="Weekly Shop")
        later = a_later_period(seed_user).start_date + timedelta(days=2)
        a_rule(
            seed_user, "Corner Market", template_id=one_off.template_id, account=card,
        )
        _charge(seed_user, card, posted_on=later)
        restate_account_opening(
            db.session, seed_user["account"], later + timedelta(days=opens_after),
        )
        db.session.commit()

        drawn, placement = self._drawn(seed_user, card)

        assert placement.kind is placed
        assert placement.definition_id == one_off.template_id
        assert (drawn.suggested_add is not None) is (placed is PlacementKind.PLACE)
        assert [
            "would go on Checking, whose books open on" in reason
            for reason in drawn.choices.reasons
        ] == ([True] if placed is PlacementKind.UNRESOLVED else EMPTY_LIST)

    @pytest.mark.parametrize(("opens_late", "refused"), [
        ("Rainy Day", True), ("Checking", False),
    ])
    def test_one_kept_on_savings_is_asked_of_savings_books(
        self, seed_user, card, savings, opens_late, refused,
    ):
        """Not of Checking's, which pays the card: the row goes on Savings.

        Savings open too late, the page and the door name it.  Checking open too late, the
        page offers the envelope and the door files the $40.00 in it.
        """
        one_off = a_one_off_envelope(seed_user, name="Weekly Shop", account=savings)
        later = a_later_period(seed_user).start_date + timedelta(days=2)
        a_rule(
            seed_user, "Corner Market", template_id=one_off.template_id, account=card,
        )
        line = _charge(seed_user, card, posted_on=later)
        restate_account_opening(
            db.session, savings if refused else seed_user["account"], later,
        )
        db.session.commit()

        drawn, placement = self._drawn(seed_user, card)

        assert (drawn.suggested_add is not None) is placement.places is not refused
        if refused:
            told = self._refused(seed_user, card, line, template_id=one_off.template_id)
            assert f"would go on {opens_late}, whose books open on {later}" in told
            assert drawn.choices.reasons[0].endswith(told.removesuffix("  Nothing was changed."))
        else:
            created = _file(seed_user, card, line, template_id=one_off.template_id)
            assert _planned_on(event(created.entry_id)) == savings.id
            assert _balance(seed_user, card, later) == Decimal("-540.00")

    def test_an_answer_naming_an_envelope_checking_already_has_still_files(
        self, seed_user, card, line,
    ):
        """That envelope is there to hold it, whenever Checking opened."""
        envelope = _groceries(seed_user)
        a_rule(
            seed_user, "Corner Market", template_id=envelope.template_id, account=card,
        )
        db.session.commit()

        drawn, placement = self._drawn(seed_user, card)

        assert placement.kind is PlacementKind.RECORD_IN
        assert text_of(drawn.suggested_add.says) == "add it to Groceries, your rule for this store"
        assert drawn.choices.reasons == EMPTY_TUPLE
        _file(seed_user, card, line, transaction_id=envelope.id)
        assert _left_in(envelope.id) == Decimal("160.00")

    def test_an_envelope_checking_already_has_takes_the_charge(self, seed_user, card, line):
        """The remedy the refusal names: the money moved on the card."""
        envelope = _groceries(seed_user)

        _file(seed_user, card, line, transaction_id=envelope.id)

        assert _left_in(envelope.id) == Decimal("160.00")
        assert _balance(seed_user, card) == Decimal("-540.00")


class TestANewEnvelopeAnswerJoinsOneWhereANewOneWouldGo:
    """*A new envelope called Vacation*, answered for a card Checking pays (step#5116).

    A recorded Decision of 2026-12-29.  Such an answer joins an envelope of that name and
    category already in the paycheck, so one is not made beside it.  Savings' own Vacation is
    another plan: it is offered for the owner to pick, and the answer passes it by.  Until
    then it joined Savings' and came to name it, for every later statement.
    """

    @pytest.fixture(autouse=True)
    def _answered(self, seed_user, card):
        """The merchant of every charge here is answered *a new envelope called Vacation*."""
        a_rule(
            seed_user, "Corner Market", envelope_name="Vacation",
            category_id=seed_user["categories"]["Groceries"].id, account=card,
        )

    @staticmethod
    def _placed(seed_user, card, line):
        """What the answer comes to for *line* on the card's page."""
        return review_set(a_scope(seed_user, card)).creatable_line(line.id).placement

    @staticmethod
    def _answer():
        """The stored answer, as ``(the definition it names, the name it would make)``."""
        rule = db.session.query(MerchantRule).one()
        return rule.template_id, rule.envelope_name

    def test_with_one_on_savings_alone_it_makes_one_on_checking(self, seed_user, card, savings):
        """The $40.00 is in the new one, which the answer names from then on."""
        on_savings = a_one_off_envelope(seed_user, name="Vacation", account=savings)
        line = _charge(seed_user, card)

        placement = self._placed(seed_user, card, line)
        assert placement.creates
        created = _file(seed_user, card, line, new_envelope=placement.new_envelope)

        assert _planned_on(event(created.entry_id)) == seed_user["account"].id
        assert purchases_of(on_savings) == EMPTY_TUPLE
        assert self._answer() == (created.template_id, None)
        assert created.template_id != on_savings.template_id

    def test_with_one_on_each_it_joins_the_one_on_checking(self, seed_user, card, savings):
        """One candidate and no guess: *already holds 2 of them* was what it said."""
        a_one_off_envelope(seed_user, name="Vacation", account=savings)
        on_checking = a_one_off_envelope(seed_user, name="Vacation")
        line = _charge(seed_user, card)

        placement = self._placed(seed_user, card, line)
        assert placement.kind is PlacementKind.RECORD_IN
        assert placement.destination.transaction_id == on_checking.id
        _file(seed_user, card, line, transaction_id=on_checking.id)

        assert self._answer() == (on_checking.template_id, None)

    def test_savings_own_picked_once_by_hand_is_that_line_alone(self, seed_user, card, savings):
        """The pick is filed, the answer stands, and the next charge makes Checking's."""
        on_savings = a_one_off_envelope(seed_user, name="Vacation", account=savings)

        _file(seed_user, card, _charge(seed_user, card), transaction_id=on_savings.id)
        following = _charge(seed_user, card, posted_on=_day(seed_user, 6))

        assert [one.side.account_id for one in purchases_of(on_savings)] == [card.id]
        assert self._answer() == (None, "Vacation")
        assert self._placed(seed_user, card, following).creates

    def test_the_next_paychecks_charge_goes_where_this_one_did(self, seed_user, card):
        """Both go in Checking's Vacation: the first here, the next put in its paycheck."""
        vacation = a_one_off_envelope(seed_user, name="Vacation")
        first = _charge(seed_user, card)
        following = _charge(
            seed_user, card, posted_on=a_later_period(seed_user).start_date,
        )

        def _next_goes_in():
            placement = self._placed(seed_user, card, following)
            assert placement.kind is PlacementKind.PLACE
            return placement.definition_id

        assert self._placed(seed_user, card, first).kind is PlacementKind.RECORD_IN
        assert _next_goes_in() == vacation.template_id
        _file(seed_user, card, first, transaction_id=vacation.id)

        assert _next_goes_in() == vacation.template_id

    def test_another_merchants_charge_in_savings_own_is_none_to_join(
        self, seed_user, card, savings,
    ):
        """It makes none on Checking, so the charge after it is the one that does."""
        on_savings = a_one_off_envelope(seed_user, name="Vacation", account=savings)
        a_rule(
            seed_user, "Harbor Inn", account=card, template_id=on_savings.template_id,
        )
        other = a_bank_line(
            seed_user, an_import(seed_user, card), amount="-75.00",
            posted_on=_day(seed_user), description="Harbor Inn", merchant="Harbor Inn",
        )
        following = _charge(seed_user, card, posted_on=_day(seed_user, 6))

        assert self._placed(seed_user, card, other).kind is PlacementKind.RECORD_IN
        _file(seed_user, card, other, transaction_id=on_savings.id)

        assert self._placed(seed_user, card, following).creates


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
            "checking": lambda: {"transaction_id": db.session.query(Transaction).one().id},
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


class TestACardsMerchantNamesAnEnvelopeElsewhere:
    """A standing answer on the card, which the old key could not store."""

    def test_the_answer_is_stored_and_files_the_next_import(self, seed_user, card):
        """Stated through the door, then applied by an import with no press."""
        envelope = _groceries(seed_user)
        db.session.commit()

        recorded = _stated(seed_user, card, envelope)
        assert recorded.refused == EMPTY_TUPLE

        statement = an_import(seed_user, card)
        _charge(seed_user, card, statement=statement)
        filing = file_new_swipes(a_scope(seed_user, card), statement.id)
        db.session.commit()

        assert filing.filed_count == 1
        (bought,) = all_events()
        assert [share.plan for share in bought.shares] == [Plan(envelope.id)]
        assert bought.side.account_id == card.id

    def test_an_envelope_on_savings_is_an_answer_and_files_the_next_import(
        self, seed_user, card, savings,
    ):
        """As one on Checking is: stated through the door, then applied with no press."""
        vacation = _groceries(seed_user, account=savings)
        db.session.commit()

        recorded = _stated(seed_user, card, vacation)
        assert (len(recorded.stated), recorded.refused) == (1, EMPTY_TUPLE)

        statement = an_import(seed_user, card)
        _charge(seed_user, card, statement=statement)
        assert file_new_swipes(a_scope(seed_user, card), statement.id).filed_count == 1
        db.session.commit()

        assert _left_in(vacation.id) == Decimal("160.00")

    def test_an_envelope_moved_off_an_hsa_stops_its_answer_and_the_line_says_so(self, seed_user):
        """An HSA's lines go in its own envelopes alone, and Groceries is on Checking now.

        A recorded Decision of 2026-12-29: the move is let through and the line gives the
        reason.  The line named two reasons until then, and neither was so.
        """
        hsa = create_account_of_type(seed_user, db.session, "HSA", "Health Savings")
        moved_away = _groceries(seed_user, account=hsa)
        a_rule(
            seed_user, "Corner Market", template_id=moved_away.template_id, account=hsa,
        )
        definition = moved_away.template
        write_accounts(definition, moved(
            accounts_of(definition),
            MoneyAccounts(
                account_id=seed_user["account"].id, from_account_id=None, to_account_id=None,
            ),
            None,
        ), NO_GOALS)
        _charge(seed_user, hsa, posted_on=a_later_period(seed_user).start_date)

        drawn = only_line(seed_user, hsa)

        assert drawn.suggested_add is None
        assert drawn.choices.reasons == (
            "You file Corner Market in Groceries, and this pay period has none that can take "
            "a purchase -- it may not have been generated here, it may have closed at a fixed "
            "figure, or it may be on an account this statement's lines cannot go in.",
        )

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
