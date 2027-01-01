"""*Always put La Cocina there?*: which saved purchases earn the question, and what a Yes says.

step#7759.  The question is asked under a line just answered, for a store with no rule yet.  Each
case runs the REAL door (:func:`_pressed`) and asks about what it says it saved, because a case
that wrote the door's answer for itself would agree with the offer by construction.
"""

from datetime import timedelta

from sqlalchemy import text

from app import ref_cache
from app.enums import CardItemKindEnum
from app.extensions import db
from app.services.statement_match import (
    Consent,
    NewEnvelope,
    PurchaseCreation,
    ReviewedBatch,
    RuleAnswer,
    RuleSubmission,
    always_offers,
    apply_reviewed,
    review_set,
)
from app.utils.dates import display_today
from tests._empty import EMPTY_DICT, EMPTY_LIST, EMPTY_TUPLE
from tests._events import match_on, matched, unmatched
from tests._filed_lines import (
    a_one_off_envelope,
    an_envelope,
    an_unexplained_outflow,
    answered,
    filed_by,
)
from tests._ledger_rows import a_purchase
from tests._made_transfers import a_card
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, a_merchant, a_rule, an_import, the_merchant_id
from tests._test_helpers import a_later_period


def _pressed(scope, *creations):
    """Press *creations* and return ``(applied, offers)``: what was saved, and what is asked.

    Args:
        scope: The pass they are applied against.
        *creations: :class:`PurchaseCreation` values, each a line and where it goes.
    """
    pressed = answered(scope, *creations)
    applied = apply_reviewed(
        ReviewedBatch(
            consent=Consent.TICKED, matches=(), incomes=(), skips=(), transfers=(),
            creations=pressed,
        ),
        scope,
    ).applied
    return applied, always_offers(pressed, applied, scope)


def _a_swipe(seed_user, amount="-35.72"):
    """Return one line from Lowe's no item explains, staged."""
    return an_unexplained_outflow(seed_user, merchant="Lowe's", amount=amount)


class TestWhereTheStoreGoesNextTime:
    """One rule for each place a purchase can go, named as a rule names it."""

    def test_an_envelope_he_has_is_named_by_its_template(self, seed_user):
        """This paycheck's Home Improvement: the rule is every paycheck's.

        The line's envelope is one paycheck's item, and a rule naming that item would end with
        the paycheck.
        """
        envelope = an_envelope(seed_user, name="Home Improvement")
        line = _a_swipe(seed_user)
        db.session.commit()

        _applied, offers = _pressed(
            a_scope(seed_user),
            PurchaseCreation(line_id=line.id, transaction_id=envelope.id),
        )

        assert set(offers) == {line.id}
        offer = offers[line.id]
        assert offer.merchant == "Lowe's"
        assert offer.item_value is None
        assert offer.rule == RuleSubmission(
            merchant_id=the_merchant_id(seed_user, "Lowe's"),
            answer=RuleAnswer.TEMPLATE, template_id=envelope.template_id,
        )

    def test_one_picked_from_another_envelope_is_named_the_same_way(self, seed_user):
        """Amazon is in the paycheck before; the line's own paycheck has none, so it is added."""
        amazon = a_one_off_envelope(seed_user, name="Amazon")
        line = a_bank_line(
            seed_user, an_import(seed_user), amount="-35.72", merchant="Lowe's",
            posted_on=a_later_period(seed_user).start_date,
        )
        db.session.commit()

        _applied, offers = _pressed(
            a_scope(seed_user),
            PurchaseCreation(line_id=line.id, template_id=amazon.template_id),
        )

        assert offers[line.id].rule == RuleSubmission(
            merchant_id=the_merchant_id(seed_user, "Lowe's"),
            answer=RuleAnswer.TEMPLATE, template_id=amazon.template_id,
        )

    def test_a_new_envelope_is_named_by_what_he_typed(self, seed_user):
        """Decking, under Groceries: a later paycheck with none gets one of its own."""
        line = _a_swipe(seed_user)
        category_id = seed_user["categories"]["Groceries"].id
        db.session.commit()

        _applied, offers = _pressed(
            a_scope(seed_user),
            PurchaseCreation(
                line_id=line.id,
                new_envelope=NewEnvelope(name="Decking", category_id=category_id),
            ),
        )

        assert offers[line.id].rule == RuleSubmission(
            merchant_id=the_merchant_id(seed_user, "Lowe's"),
            answer=RuleAnswer.NEW_ENVELOPE, envelope_name="Decking", category_id=category_id,
        )

    def test_a_cards_own_fee_is_named_as_one(self, seed_user):
        """A late fee: the form sends the card's item, which no envelope's id could say."""
        card = a_card(seed_user)
        line = a_bank_line(
            seed_user, an_import(seed_user, card), amount="-35.00", merchant="Late Fee",
            posted_on=seed_user["bootstrap_period"].start_date,
        )
        db.session.commit()

        _applied, offers = _pressed(
            a_scope(seed_user, card),
            PurchaseCreation(line_id=line.id, card_item=CardItemKindEnum.FEE),
        )

        offer = offers[line.id]
        assert offer.item_value == f"item:{ref_cache.card_item_kind_id(CardItemKindEnum.FEE)}"
        assert offer.rule == RuleSubmission(
            merchant_id=the_merchant_id(seed_user, "Late Fee", account=card),
            answer=RuleAnswer.CARD_ITEM, card_item=CardItemKindEnum.FEE,
        )


class TestWhenNothingIsAsked:
    """A question whose Yes could not be saved, or that he has answered, is not drawn."""

    def test_of_a_line_that_was_refused(self, seed_user):
        """Two pressed and one saved: the other is matched already, so its press is refused.

        A rule taken from what was pressed would outlive the purchase, and the next import would
        file that store with no press at all.
        """
        envelope = an_envelope(seed_user, name="Home Improvement")
        garden = an_envelope(seed_user, name="Garden")
        first = _a_swipe(seed_user)
        second = an_unexplained_outflow(seed_user, merchant="Amazon", amount="-12.10")
        db.session.commit()
        filed_by(seed_user, second, garden, by_rule=False)
        db.session.commit()

        applied, offers = _pressed(
            a_scope(seed_user),
            PurchaseCreation(line_id=first.id, transaction_id=envelope.id),
            PurchaseCreation(line_id=second.id, transaction_id=envelope.id),
        )

        assert [item.line_ids for item in applied] == [(first.id,)]
        assert set(offers) == {first.id}

    def test_when_nothing_was_saved(self, seed_user):
        """The one line pressed is refused."""
        envelope = an_envelope(seed_user, name="Home Improvement")
        garden = an_envelope(seed_user, name="Garden")
        line = _a_swipe(seed_user)
        db.session.commit()
        filed_by(seed_user, line, garden, by_rule=False)
        db.session.commit()

        applied, offers = _pressed(
            a_scope(seed_user),
            PurchaseCreation(line_id=line.id, transaction_id=envelope.id),
        )

        assert applied == EMPTY_TUPLE
        assert offers == EMPTY_DICT

    def test_of_a_store_he_has_a_rule_for(self, seed_user):
        """Lowe's goes in Home Improvement by rule, and he puts one purchase in Garden.

        That is usually this one purchase, so his rule is left as he gave it.
        """
        home = an_envelope(seed_user, name="Home Improvement")
        garden = an_envelope(seed_user, name="Garden")
        a_rule(seed_user, "Lowe's", template_id=home.template_id)
        line = _a_swipe(seed_user)
        db.session.commit()

        applied, offers = _pressed(
            a_scope(seed_user),
            PurchaseCreation(line_id=line.id, transaction_id=garden.id),
        )

        assert [item.line_ids for item in applied] == [(line.id,)]
        assert offers == EMPTY_DICT

    def test_of_an_envelope_he_has_put_away(self, seed_user):
        """Home Improvement is archived, and the paycheck's own one is still there to use.

        The purchase is saved in it.  A rule may name only an envelope he still keeps.
        """
        envelope = an_envelope(seed_user, name="Home Improvement")
        envelope.template.archive(display_today())
        line = _a_swipe(seed_user)
        db.session.commit()

        applied, offers = _pressed(
            a_scope(seed_user),
            PurchaseCreation(line_id=line.id, transaction_id=envelope.id),
        )

        assert [item.line_ids for item in applied] == [(line.id,)]
        assert offers == EMPTY_DICT

    def test_of_a_line_that_names_no_store(self, seed_user):
        """There is nobody a rule could be about."""
        envelope = an_envelope(seed_user)
        line = a_bank_line(
            seed_user, an_import(seed_user), amount="-57.96",
            posted_on=seed_user["bootstrap_period"].start_date,
            description="POINT OF SALE DEBIT L340 THING",
        )
        db.session.commit()

        applied, offers = _pressed(
            a_scope(seed_user),
            PurchaseCreation(line_id=line.id, transaction_id=envelope.id),
        )

        assert [(item.line_ids, item.merchant) for item in applied] == [((line.id,), None)]
        assert offers == EMPTY_DICT


class TestOnceForEachStore:
    """A rule is one fact for each store, and an import can hold a dozen of its lines (ruling#184).

    The question is under the first line of the store he puts somewhere since the import.
    """

    def _saved(self, seed_user, line, envelope):
        """Put one line in an envelope, and return the lines the question is under."""
        _applied, offers = _pressed(
            a_scope(seed_user),
            PurchaseCreation(line_id=line.id, transaction_id=envelope.id),
        )
        db.session.commit()
        return list(offers)

    def test_it_is_not_asked_again_under_the_next_line(self, seed_user):
        """Two Lowe's lines, each its own press; then one from Amazon, which is another store."""
        home = an_envelope(seed_user, name="Home Improvement")
        first, second = _a_swipe(seed_user), _a_swipe(seed_user, "-12.10")
        other = an_unexplained_outflow(seed_user, merchant="Amazon", amount="-20.00")
        db.session.commit()

        assert self._saved(seed_user, first, home) == [first.id]
        assert self._saved(seed_user, second, home) == EMPTY_LIST
        assert self._saved(seed_user, other, home) == [other.id]

    def test_two_lines_in_one_press_are_asked_about_once(self, seed_user):
        """Under the first of them."""
        home = an_envelope(seed_user, name="Home Improvement")
        first, second = _a_swipe(seed_user), _a_swipe(seed_user, "-12.10")
        db.session.commit()

        applied, offers = _pressed(
            a_scope(seed_user),
            *(PurchaseCreation(line_id=line.id, transaction_id=home.id)
              for line in (first, second)),
        )

        assert [item.line_ids for item in applied] == [(first.id,), (second.id,)]
        assert list(offers) == [first.id]

    def test_the_next_import_asks_again(self, seed_user):
        """He said nothing the last time, and a week has gone by."""
        home = an_envelope(seed_user, name="Home Improvement")
        first = _a_swipe(seed_user)
        db.session.commit()
        self._saved(seed_user, first, home)
        second = _a_swipe(seed_user, "-12.10")
        db.session.commit()

        assert self._saved(seed_user, second, home) == [second.id]

    def test_a_line_that_was_undone_asked_nothing(self, seed_user):
        """The question went with its line, so the next line asks it."""
        home = an_envelope(seed_user, name="Home Improvement")
        first, second = _a_swipe(seed_user), _a_swipe(seed_user, "-12.10")
        db.session.commit()
        self._saved(seed_user, first, home)
        unmatched(match_on(first.id))
        db.session.commit()

        assert self._saved(seed_user, second, home) == [second.id]

    def test_nor_did_one_no_rule_could_be_about(self, seed_user):
        """The first went in an envelope he has put away, which no rule may name."""
        home = an_envelope(seed_user, name="Home Improvement")
        garden = an_envelope(seed_user, name="Garden")
        garden.template.archive(display_today())
        first, second = _a_swipe(seed_user), _a_swipe(seed_user, "-12.10")
        db.session.commit()

        assert self._saved(seed_user, first, garden) == EMPTY_LIST
        assert self._saved(seed_user, second, home) == [second.id]

    def test_nor_did_one_matched_to_a_purchase_of_his(self, seed_user):
        """A match adds nothing, so there was nothing to always do."""
        home = an_envelope(seed_user, name="Home Improvement")
        first, second = _a_swipe(seed_user), _a_swipe(seed_user, "-12.10")
        matched(first, a_purchase(seed_user, home, amount="35.72"))
        db.session.commit()

        assert self._saved(seed_user, second, home) == [second.id]

    def test_nor_did_one_an_import_added_by_a_rule_since_taken_back(self, seed_user):
        """He pressed nothing for it."""
        home = an_envelope(seed_user, name="Home Improvement")
        first, second = _a_swipe(seed_user), _a_swipe(seed_user, "-12.10")
        db.session.commit()
        filed_by(seed_user, first, home, by_rule=True)
        db.session.commit()

        assert self._saved(seed_user, second, home) == [second.id]

    def test_a_cards_fee_is_asked_about_once_too(self, seed_user):
        """Two late fees, put under the card's own Fees item."""
        card = a_card(seed_user)
        statement = an_import(seed_user, card)
        lines = [
            a_bank_line(
                seed_user, statement, amount=amount, merchant="Late Fee",
                posted_on=seed_user["bootstrap_period"].start_date,
            )
            for amount in ("-35.00", "-29.00")
        ]
        db.session.commit()

        asked = []
        for line in lines:
            _applied, offers = _pressed(
                a_scope(seed_user, card),
                PurchaseCreation(line_id=line.id, card_item=CardItemKindEnum.FEE),
            )
            db.session.commit()
            asked.append(list(offers))

        assert asked == [[lines[0].id], EMPTY_LIST]


def test_the_store_asked_about_is_the_one_the_door_saved_it_under(seed_user):
    """An import names the store while he is pressing (finding BI-495).

    The page he pressed on had read the line with no store.  The door reads it again, locked, and
    saves it under Amazon, so Amazon is what is asked about: a question made from the page's own
    read would not be asked at all.
    """
    envelope = an_envelope(seed_user)
    line = a_bank_line(
        seed_user, an_import(seed_user), amount="-57.96",
        posted_on=seed_user["bootstrap_period"].start_date + timedelta(days=5),
        description="POINT OF SALE DEBIT L340 THING",
    )
    amazon = a_merchant(seed_user, "Amazon")
    again = an_import(seed_user)
    db.session.commit()
    scope = a_scope(seed_user)
    assert {one.line_id: one.merchant_id for one in review_set(scope).unmatched} == {
        line.id: None,
    }
    # The import's own write, from a second connection: a sighting that names the store (ruling
    # R-BI16).  The line itself is not written, and it reads its store as the earliest naming one.
    with db.engine.connect() as connection:
        connection.execute(
            text(
                "INSERT INTO budget.statement_line_sightings "
                "(account_id, line_id, import_id, description, merchant_id) "
                "VALUES (:account, :line, :shown_by, :description, :merchant)"
            ),
            {
                "account": line.account_id, "line": line.id, "shown_by": again.id,
                "description": "POINT OF SALE DEBIT L340 THING (Amazon)", "merchant": amazon.id,
            },
        )
        connection.commit()

    _applied, offers = _pressed(
        scope, PurchaseCreation(line_id=line.id, transaction_id=envelope.id),
    )

    assert [(one.merchant, one.rule.merchant_id) for one in offers.values()] == [
        ("Amazon", amazon.id),
    ]
    db.session.rollback()
