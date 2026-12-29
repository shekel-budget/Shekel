"""A card's interest or a fee, recorded from its statement under the item the card owns.

step#1247, task#6725, ruling#6720: *"Add two choices to that list, "Interest"
and "Fee".  Neither uses an envelope or earns cash back, and a real interest
charge replaces the app's own figure.  You could also set a rule so later ones
file themselves."*

A line recorded under one is an entry of the card's Interest or its Fees item,
in the item's row for the paycheck holding the day it was made.  Money the card
company gives back goes under the same item, below zero.  An act is taken back
as any other is, and the item goes with its last row.

The figures and the merchant names are made up.  $19.94 is the interest
``test_card_interest_for_a_cycle.py`` works out by hand for a missed $800.00.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import (
    CardItemKindEnum,
    StatementSourceEnum,
    StatusEnum,
)
from app.exceptions import ValidationError
from app.extensions import db
from app.models.card_item import CardItem
from app.models.merchant_rule import MerchantRule
from app.models.transaction import Transaction
from app.services import balance_at, statement_match
from app.services.balance_at import (
    BalanceContext,
    card_rewards,
    InterestRecorded,
    statement_closed_on,
)
from app.services.card_item import card_item_for, held_item
from app.services.card_terms import set_terms
from app.services.statement_match import (
    Consent,
    NewEnvelope,
    PlacementKind,
    PurchaseCreation,
    ReviewedBatch,
    RuleAnswer,
    apply_reviewed,
    file_new_swipes,
    review_set,
    state_rules,
    parse_item_token,
    RuleView,
)
from app.services.statement_match._item_lines import ItemChoice, item_choices_on, item_token
from tests._card_charges import visa_at_29_owing_800
from tests._card_items import charged_under
from tests._cards import give_it_its_payment
from tests._empty import EMPTY_DICT, EMPTY_TUPLE
from tests._events import HowKnown, matches, purchases_of
from tests._filed_lines import add_purchase, answered
from tests._ledger_rows import a_transaction
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, a_rule, a_statement, an_import
from tests._test_helpers import create_account_of_type, last_covered_day
from tests.test_services.test_card_interest_for_a_cycle import _charge
from tests.test_services.test_card_interest_is_owed import _owes, _pass
from tests.test_services.test_statement_match._builders import the_accounts

_INTEREST = CardItemKindEnum.INTEREST
_FEE = CardItemKindEnum.FEE

#: What a card's statement might call each, and a store beside them.
_CHARGED = "INTEREST CHARGE PURCHASES"
_LATE = "PAST DUE FEE"
_STORE = "Corner Market"

#: What the card is opened owing.
_OWED = Decimal("-800.00")


@pytest.fixture(name="card")
def _card(seed_user):
    """The owner's one credit card, owing $800.00, paid from Checking after this paycheck."""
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


def _day(seed_user, offset=5):
    """Return a day *offset* days into the seeded paycheck."""
    return seed_user["bootstrap_period"].start_date + timedelta(days=offset)


def _line(seed_user, card, merchant, amount, *, on=None, statement=None):
    """Stage and commit one line of *card*'s OFX statement, posted *on*."""
    line = a_bank_line(
        seed_user,
        statement or an_import(
            seed_user, card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
        ),
        amount=amount, posted_on=_day(seed_user) if on is None else on,
        description=merchant, merchant=merchant,
    )
    db.session.commit()
    return line


def _record(seed_user, account, line, kind):
    """Record *line* under *account*'s item of *kind*, as the page's ADD does; committed."""
    recorded = add_purchase(
        seed_user, PurchaseCreation(line_id=line.id, card_item=kind),
        account=account,
    )
    db.session.commit()
    return recorded


def _press(seed_user, card, *creations):
    """Apply *creations* together, as one press of the card's Reconcile page; committed."""
    scope = a_scope(seed_user, card)
    outcome = apply_reviewed(
        ReviewedBatch(
            skips=(), consent=Consent.TICKED, matches=(), incomes=(),
            transfers=(), creations=answered(scope, *creations),
        ),
        scope,
    )
    db.session.commit()
    return outcome


def _file(seed_user, card, statement):
    """File *statement*'s lines by the owner's rules, as the import does; committed."""
    filing = file_new_swipes(a_scope(seed_user, card), statement.id)
    db.session.commit()
    return filing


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


def _row(recorded):
    """Return the row the act *recorded* put its entry on."""
    return db.session.get(Transaction, recorded.transaction_id)


class TestWhereALineOfACardCanGo:
    """The two choices, and the one answer every reader of them takes."""

    def test_a_card_offers_both_before_it_owns_either(self, card):
        """Named as the first charge will name them, and nothing is made by asking."""
        assert item_choices_on(card.id) == {
            _INTEREST: ItemChoice(kind=_INTEREST, name="Interest", template_id=None),
            _FEE: ItemChoice(kind=_FEE, name="Fees", template_id=None),
        }
        assert db.session.query(CardItem).count() == 0

    def test_an_item_the_owner_renamed_is_offered_by_its_new_name(
        self, seed_user, card,
    ):
        """The choice stays "Interest"; what it is recorded under is the item's name."""
        _record(seed_user, card, _line(seed_user, card, _CHARGED, "-19.94"), _INTEREST)
        item = held_item(card.id, _INTEREST)
        item.name = "Visa interest"
        db.session.commit()

        choice = item_choices_on(card.id)[_INTEREST]
        assert (choice.label, choice.name) == ("Interest", "Visa interest")
        assert choice.as_home == {item.id: "Visa interest"}

    @pytest.mark.usefixtures("card")
    def test_no_other_account_offers_one(self, seed_user):
        """Checking owns no item, though its owner has a card."""
        assert item_choices_on(seed_user["account"].id) == EMPTY_DICT

    @pytest.mark.usefixtures("card")
    def test_what_a_control_submits_reads_back(self):
        """The two tokens, and no other value: cash back is known by the bank's own words."""
        assert parse_item_token(item_token(_INTEREST)) is _INTEREST
        assert parse_item_token(item_token(_FEE)) is _FEE
        for other in (
            item_token(CardItemKindEnum.CASH_BACK), "item:", "item:999",
            "item:01", "new", "5", "", None, 5,
        ):
            assert parse_item_token(other) is None


class TestAChargeRecorded:
    """One press of ADD with Interest or Fee picked."""

    @pytest.mark.parametrize("kind,merchant,amount,name", (
        (_INTEREST, _CHARGED, "19.94", "Interest"),
        (_FEE, _LATE, "29.00", "Fees"),
    ))
    def test_it_is_an_entry_under_the_cards_item(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self, seed_user, card, kind, merchant, amount, name,
    ):
        """The item is made, its row is Paid on the bank's day, and the card owes the charge.

        -800.00 - 19.94 = -819.94, and -800.00 - 29.00 = -829.00.  Checking
        holds what it held.
        """
        line = _line(seed_user, card, merchant, f"-{amount}")
        checking = _balance(seed_user, seed_user["account"])

        recorded = _record(seed_user, card, line, kind)

        item = held_item(card.id, kind)
        row = _row(recorded)
        assert item.name == name
        assert (row.template_id, row.account_id) == (item.id, card.id)
        assert row.pay_period_id == seed_user["bootstrap_period"].id
        assert row.status_id == ref_cache.status_id(StatusEnum.DONE)
        # The item plans nothing, as Cash back's does, so its row does not.
        assert row.estimated_amount is None
        (entry,) = purchases_of(row)
        assert (entry.amount, entry.happened_on) == (Decimal(amount), line.posted_on)
        assert entry.side.bank_day.day == line.posted_on
        assert entry.side.bank_day.known is HowKnown.BANK
        assert _balance(seed_user, card) == _OWED - Decimal(amount)
        assert _balance(seed_user, seed_user["account"]) == checking

    def test_it_uses_no_envelope_and_makes_none(self, seed_user, card):
        """Groceries, open in the same paycheck, holds what it held: nothing."""
        groceries = a_transaction(
            seed_user, name="Groceries", amount="200.00", is_envelope=True,
        )
        db.session.commit()

        recorded = _record(
            seed_user, card, _line(seed_user, card, _CHARGED, "-19.94"), _INTEREST,
        )

        assert (recorded.card_item, recorded.envelope_label) == (_INTEREST, "Interest")
        assert purchases_of(groceries) == EMPTY_TUPLE
        # Groceries' row and the item's: no third.
        assert db.session.query(Transaction).count() == 2

    def test_two_in_one_paycheck_share_the_items_row(self, seed_user, card):
        """The second joins it, and each keeps the day the bank took it.

        -800.00 - 19.94 - 0.50 = -820.44.
        """
        first = _line(seed_user, card, _CHARGED, "-19.94")
        second = _line(
            seed_user, card, "INTEREST CHARGE CASH ADVANCES", "-0.50",
            on=_day(seed_user, 6),
        )

        outcome = _press(
            seed_user, card,
            PurchaseCreation(line_id=first.id, card_item=_INTEREST),
            PurchaseCreation(line_id=second.id, card_item=_INTEREST),
        )

        assert outcome.refused == EMPTY_TUPLE
        (row,) = db.session.query(Transaction).all()
        assert [
            (entry.amount, entry.side.bank_day.day) for entry in purchases_of(row)
        ] == [
            (Decimal("19.94"), first.posted_on), (Decimal("0.50"), second.posted_on),
        ]
        assert _balance(seed_user, card) == Decimal("-820.44")

    def test_interest_and_a_fee_are_two_items(self, seed_user, card):
        """Each under its own, in one paycheck: -800.00 - 19.94 - 29.00 = -848.94."""
        interest = _record(
            seed_user, card, _line(seed_user, card, _CHARGED, "-19.94"), _INTEREST,
        )
        fee = _record(
            seed_user, card, _line(seed_user, card, _LATE, "-29.00"), _FEE,
        )

        assert interest.transaction_id != fee.transaction_id
        assert _balance(seed_user, card) == Decimal("-848.94")

    def test_one_given_back_goes_under_the_same_item_below_zero(
        self, seed_user, card,
    ):
        """A $29.00 fee and its return: -800.00 - 29.00 + 29.00 = -800.00."""
        _record(seed_user, card, _line(seed_user, card, _LATE, "-29.00"), _FEE)

        back = _record(
            seed_user, card,
            _line(seed_user, card, "FEE REVERSAL", "29.00", on=_day(seed_user, 6)),
            _FEE,
        )

        assert back.records_a_refund
        assert [entry.amount for entry in purchases_of(_row(back))] == [
            Decimal("29.00"), Decimal("-29.00"),
        ]
        assert _balance(seed_user, card) == _OWED


class TestAnUndo:
    """The act is taken back whole, as any other a press made."""

    def test_the_only_charge_takes_its_row_and_its_item(self, seed_user, card):
        """Nothing is left of it and the line waits again."""
        line = _line(seed_user, card, _CHARGED, "-19.94")
        recorded = _record(seed_user, card, line, _INTEREST)

        statement_match.release_match(
            recorded.match_id, seed_user["user"].id, card.id,
        )
        db.session.commit()

        assert held_item(card.id, _INTEREST) is None
        assert db.session.query(Transaction).count() == 0
        assert _balance(seed_user, card) == _OWED
        assert [one.line.line_id for one in review_set(a_scope(seed_user, card)).creatable] == [
            line.id,
        ]

    def test_a_rule_naming_the_item_outlives_it(self, seed_user, card):
        """The rule names the kind, so the next charge makes the item again and files."""
        a_rule(seed_user, _CHARGED, card_item=_INTEREST, account=card)
        recorded = _record(
            seed_user, card, _line(seed_user, card, _CHARGED, "-19.94"), _INTEREST,
        )
        statement_match.release_match(
            recorded.match_id, seed_user["user"].id, card.id,
        )
        db.session.commit()

        rule = db.session.query(MerchantRule).one()
        assert RuleAnswer.of(rule) is RuleAnswer.CARD_ITEM
        placement, = (
            one.placement for one in review_set(a_scope(seed_user, card)).creatable
        )
        assert placement.kind is PlacementKind.CARD_ITEM

    def test_an_answer_asking_for_an_envelope_of_that_name_still_asks_for_one(
        self, seed_user, card,
    ):
        """One line filed under Interest is no word on where the merchant's others go.

        The owner put the item in a category, so the item and the envelope the
        answer asks for share both name and category; an envelope filed into
        that way would have become what the answer names.
        """
        category = seed_user["categories"]["Groceries"]
        card_item_for(card, _INTEREST).category_id = category.id
        a_rule(
            seed_user, _CHARGED, account=card,
            envelope_name="Interest", category_id=category.id,
        )

        recorded = _record(
            seed_user, card, _line(seed_user, card, _CHARGED, "-19.94"), _INTEREST,
        )

        assert _row(recorded).category_id == category.id
        rule = db.session.query(MerchantRule).one()
        assert RuleAnswer.of(rule) is RuleAnswer.NEW_ENVELOPE


class TestTheReceiptOfAPress:
    """What it says of a charge, which is no purchase the owner made."""

    def test_it_names_the_item_and_counts_it_as_nothing_else(self, seed_user, card):
        """One sentence each, a count an item, and none in the purchases' own counts."""
        interest = _line(seed_user, card, _CHARGED, "-19.94")
        fee = _line(seed_user, card, _LATE, "-29.00")
        back = _line(seed_user, card, "FEE REVERSAL", "29.00")

        outcome = _press(
            seed_user, card,
            PurchaseCreation(line_id=interest.id, card_item=_INTEREST),
            PurchaseCreation(line_id=fee.id, card_item=_FEE),
            PurchaseCreation(line_id=back.id, card_item=_FEE),
        )

        on = interest.posted_on
        assert [item.summary for item in outcome.applied] == [
            f"Recorded $19.94 your bank took on {on} under this card's Interest item.",
            f"Recorded $29.00 your bank took on {on} under this card's Fees item.",
            f"Recorded $29.00 your bank gave back on {on} under this card's Fees item.",
        ]
        assert [item.amount for item in outcome.applied] == [
            Decimal("-19.94"), Decimal("-29.00"), Decimal("29.00"),
        ]
        assert outcome.charged_under == (("Interest", 1), ("Fees", 2))
        assert outcome.charged_count == 3
        assert (
            outcome.recorded_count, outcome.refunded_count,
            outcome.envelopes_created,
        ) == (0, 0, 0)
        assert not outcome.moved_nothing

    def test_a_purchase_beside_one_is_still_a_purchase(self, seed_user, card):
        """The two counts are apart: one purchase in a new envelope, one charge."""
        charge = _line(seed_user, card, _CHARGED, "-19.94")
        bought = _line(seed_user, card, _STORE, "-40.00")

        outcome = _press(
            seed_user, card,
            PurchaseCreation(line_id=charge.id, card_item=_INTEREST),
            PurchaseCreation(line_id=bought.id, new_envelope=NewEnvelope(
                name="Snacks",
                category_id=seed_user["categories"]["Groceries"].id,
            )),
        )

        assert outcome.refused == EMPTY_TUPLE
        assert (
            outcome.recorded_count, outcome.envelopes_created, outcome.charged_count,
        ) == (1, 1, 1)


class TestTheDoorRefuses:
    """What no control offers, asked for all the same."""

    @pytest.mark.usefixtures("card")
    def test_on_an_account_that_is_no_card(self, seed_user):
        """Only a card owns an item: the line stays where it was and nothing is made."""
        checking = seed_user["account"]
        line = _line(seed_user, checking, _CHARGED, "-19.94")

        with pytest.raises(ValidationError, match="Only a credit card holds"):
            add_purchase(
                seed_user, PurchaseCreation(line_id=line.id, card_item=_INTEREST),
            )
        db.session.rollback()

        assert db.session.query(CardItem).count() == 0
        assert db.session.query(Transaction).count() == 0

    def test_a_second_place_beside_it(self, seed_user, card):
        """An entry has one parent, so an item and an envelope are not both the answer."""
        groceries = a_transaction(
            seed_user, name="Groceries", amount="200.00", is_envelope=True,
        )
        line = _line(seed_user, card, _CHARGED, "-19.94")

        with pytest.raises(ValidationError, match="Choose exactly one place"):
            add_purchase(
                seed_user,
                PurchaseCreation(
                    line_id=line.id, card_item=_INTEREST,
                    transaction_id=groceries.id,
                ),
                account=card,
            )


class TestAMerchantsRule:
    """Later lines by that name file themselves at import."""

    def test_it_files_a_charge_with_no_press(self, seed_user, card):
        """Under the item, marked as the import's own act, and the receipt counts it apart.

        -800.00 - 19.94 = -819.94.
        """
        a_rule(seed_user, _CHARGED, card_item=_INTEREST, account=card)
        statement = an_import(
            seed_user, card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
        )
        _line(seed_user, card, _CHARGED, "-19.94", statement=statement)

        filing = _file(seed_user, card, statement)

        assert (filing.withheld, filing.outcome.refused) == ((), ())
        assert filing.outcome.charged_under == (("Interest", 1),)
        assert (filing.filed_count, filing.rules_total) == (1, Decimal("-19.94"))
        assert filing.outcome.recorded_count == 0
        (match,) = matches()
        assert match.filed_at_import
        assert _balance(seed_user, card) == Decimal("-819.94")

    def test_it_files_one_given_back_too(self, seed_user, card):
        """Money in under the same rule, as a refund goes: -800.00 + 5.00 = -795.00."""
        a_rule(seed_user, _CHARGED, card_item=_INTEREST, account=card)
        statement = an_import(
            seed_user, card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
        )
        _line(seed_user, card, _CHARGED, "5.00", statement=statement)

        filing = _file(seed_user, card, statement)

        assert filing.outcome.charged_count == 1
        (row,) = db.session.query(Transaction).all()
        assert [entry.amount for entry in purchases_of(row)] == [Decimal("-5.00")]
        assert _balance(seed_user, card) == Decimal("-795.00")

    def test_it_waits_where_the_books_may_already_hold_the_charge(
        self, seed_user, card,
    ):
        """$19.94 recorded by hand, $20.10 on the statement: left for the owner, and why."""
        a_rule(seed_user, _CHARGED, card_item=_INTEREST, account=card)
        charged_under(
            seed_user, [seed_user["bootstrap_period"]], card, _INTEREST,
            ("19.94", _day(seed_user), None),
        )
        statement = an_import(
            seed_user, card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX,
        )
        _line(seed_user, card, _CHARGED, "-20.10", statement=statement)

        filing = _file(seed_user, card, statement)

        assert filing.outcome.applied == EMPTY_TUPLE
        (withheld,) = filing.withheld
        assert "your records already hold $19.94" in withheld.reason

    @pytest.mark.usefixtures("card")
    def test_on_an_account_no_longer_a_card_it_files_nothing_and_the_page_says_so(self, seed_user):
        """The answer outlived the card: the line waits, and the reason names the merchant."""
        checking = seed_user["account"]
        a_rule(seed_user, _LATE, card_item=_FEE, account=checking)
        statement = an_import(seed_user, checking)
        _line(seed_user, checking, _LATE, "-29.00", statement=statement)

        filing = _file(seed_user, checking, statement)

        assert filing.outcome.applied == EMPTY_TUPLE
        (one,) = review_set(a_scope(seed_user, checking)).creatable
        assert one.placement.kind is PlacementKind.UNRESOLVED
        assert one.placement.unresolved_reason == (
            f"You said {_LATE} is a card's fee, and this account is not a "
            f"credit card any more -- so nothing can be recorded that way "
            f"until you answer for {_LATE} again."
        )

    def test_stating_one_names_the_item_it_goes_under(self, seed_user, card):
        """The receipt's words, and restating it writes nothing."""
        said = a_statement(
            seed_user, _LATE, RuleAnswer.CARD_ITEM, account=card, card_item=_FEE,
        )

        first = state_rules((said,), seed_user["user"].id, card.id)
        db.session.commit()
        again = state_rules((said,), seed_user["user"].id, card.id)

        assert first.stated == (f"{_LATE} goes under this card's Fees item.",)
        assert (again.stated, again.unchanged_count) == ((), 1)

    def test_changing_which_item_it_names_is_a_change(self, seed_user, card):
        """Fee, then Interest: the stored answer moves."""
        a_rule(seed_user, _LATE, card_item=_FEE, account=card)
        db.session.commit()

        stated = state_rules(
            (a_statement(
                seed_user, _LATE, RuleAnswer.CARD_ITEM, account=card,
                card_item=_INTEREST,
            ),),
            seed_user["user"].id, card.id,
        )
        db.session.commit()

        assert len(stated.stated) == 1
        (held,) = RuleView.build(the_accounts(seed_user, card)).rules.values()
        assert held.card_item is _INTEREST

    @pytest.mark.usefixtures("card")
    def test_stating_one_off_a_card_is_refused(self, seed_user):
        """No key can say which accounts are cards, so the door does, and stores nothing."""
        stated = state_rules(
            (a_statement(
                seed_user, _LATE, RuleAnswer.CARD_ITEM, card_item=_FEE,
            ),),
            seed_user["user"].id, seed_user["account"].id,
        )

        (refusal,) = stated.refused
        assert "Only a credit card charges interest and fees of its own" in refusal
        assert db.session.query(MerchantRule).count() == 0


class TestOneTheOwnerRecordedByHand:
    """The books hold the charge already, so the statement's line is that one."""

    @pytest.fixture(name="by_hand")
    def _by_hand(self, seed_user, card):
        """$19.94 of interest the owner added on the card's page, not yet on a statement."""
        return charged_under(
            seed_user, [seed_user["bootstrap_period"]], card, _INTEREST,
            ("19.94", _day(seed_user), None),
        )

    def test_the_line_is_offered_it_as_its_match(self, seed_user, card, by_hand):
        """The MATCH tab proposes the entry at the bank's own figure."""
        line = _line(seed_user, card, _CHARGED, "-19.94")

        (proposal,) = review_set(a_scope(seed_user, card)).proposals
        assert [one.line_id for one in proposal.lines] == [line.id]
        assert [row.row_id for row in proposal.rows] == [
            entry.ref for entry in purchases_of(by_hand)
        ]

    def test_add_at_another_figure_is_asked_whether_it_is_the_same(
        self, seed_user, card, by_hand,
    ):
        """$20.10 on the statement: the entry under the item is what it might double.

        The question is asked of what is IN the item, whatever the bank calls the line.
        """
        line = _line(seed_user, card, _CHARGED, "-20.10")
        scope = a_scope(seed_user, card)

        held = review_set(scope).held_if_added(
            PurchaseCreation(line_id=line.id, card_item=_INTEREST),
        )

        (inside,) = held.inside_destination
        (entry,) = purchases_of(by_hand)
        assert (inside.row_id, inside.cash_amount) == (entry.ref, Decimal("-19.94"))

    @pytest.mark.usefixtures("by_hand")
    def test_add_as_a_fee_is_not_asked_about_interest(self, seed_user, card):
        """Another item's entries are not this one's."""
        line = _line(seed_user, card, _LATE, "-29.00")

        held = review_set(a_scope(seed_user, card)).held_if_added(
            PurchaseCreation(line_id=line.id, card_item=_FEE),
        )

        assert held is None or held.inside_destination == EMPTY_TUPLE


class TestWhatTheEntryDoes:
    """What the item an entry is under decides, reached from a statement's line."""

    def test_the_banks_interest_takes_the_worked_out_ones_place(
        self, seed_user, seed_periods,
    ):
        """$800.00 missed at 29%: $19.94 worked out for Feb 5 gives way to the bank's $20.31.

        800.00 + 20.31 = 820.31 on the statement and owed after it, never
        800.00 + 19.94 + 20.31 = 840.25.
        """
        card = visa_at_29_owing_800(seed_user, seed_periods)
        db.session.commit()
        closes, posted = date(2026, 2, 5), date(2026, 2, 6)
        assert _charge(card, closes) == Decimal("19.94")
        line = _line(seed_user, card, _CHARGED, "-20.31", on=posted)

        _record(seed_user, card, line, _INTEREST)

        assert _charge(card, closes) == InterestRecorded(Decimal("20.31"))
        assert statement_closed_on(card, _pass(card), closes).balance == (
            Decimal("820.31")
        )
        assert _owes(card, posted) == Decimal("820.31")

    @pytest.mark.parametrize("kind", (_INTEREST, _FEE))
    @pytest.mark.usefixtures("seed_periods")
    def test_it_earns_no_cash_back(self, seed_user, kind):
        """At 1.50%, $29.00 in an envelope earns 0.435, $0.44; under an item, nothing."""
        card = create_account_of_type(
            seed_user, db.session, "Credit Card", "Visa",
            anchor_balance=Decimal("0.00"), observed_on=date(2026, 1, 2),
        )
        db.session.flush()
        set_terms(card.id, card.user_id, date(2025, 12, 1), {
            "payment_due_day": 27, "days_from_close_to_due": 22,
            "min_payment_percent": Decimal("0.0200"),
            "min_payment_floor": Decimal("25.00"),
            "cashback_rate": Decimal("0.0150"), "auto_redeem_threshold": None,
            "credit_limit": None,
        })
        db.session.commit()
        line = _line(seed_user, card, _LATE, "-29.00", on=date(2026, 1, 20))

        def earned():
            """What the card's cash back holds, read Feb 10."""
            return card_rewards(
                card,
                BalanceContext.build(card.user_id, as_of=date(2026, 2, 10)),
            ).balance

        before = earned()
        _record(seed_user, card, line, kind)

        assert earned() == before
