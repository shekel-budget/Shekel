"""What the books may already hold a charge as, once the owner picks its envelope.

Ruling#5151, card step#4856.  A purchase already in the envelope a charge would
go in could be that charge, whatever it is called or worth.  The merchant's rule
names one such envelope, and ``test_spending_already_held`` grades that; the
owner may pick another, and then the search is over both.
"""

from decimal import Decimal

import pytest

from app.services.statement_match import (
    AddTab,
    NewEnvelope,
    PurchaseCreation,
    as_reviewed,
    review_set,
)
from app.services.statement_match._panel import (  # pylint: disable=protected-access
    AddAct,
)

from ._builders import (
    a_bank_line,
    a_one_off_envelope,
    a_purchase,
    a_rule,
    a_scope,
    an_envelope,
    an_import,
)

MERCHANT = "Food Lion"


@pytest.fixture(name="charge")
def _charge(app, seed_user):  # pylint: disable=unused-argument
    """A ``$54.12`` Food Lion charge nothing explains."""
    return a_bank_line(
        seed_user, an_import(seed_user), amount="-54.12", merchant=MERCHANT,
        posted_on=seed_user["bootstrap_period"].start_date,
        description=f"POINT OF SALE DEBIT L340 ({MERCHANT})",
    )


@pytest.fixture(name="groceries")
def _groceries(app, seed_user):  # pylint: disable=unused-argument
    """The envelope a rule would name."""
    return an_envelope(seed_user)


@pytest.fixture(name="household")
def _household(app, seed_user):  # pylint: disable=unused-argument
    """Another envelope, holding ``$50.00`` logged under another store's name."""
    household = an_envelope(seed_user, name="Household")
    a_purchase(seed_user, household, amount="50.00", description="Target")
    return household


def _labels(held):
    """Return what *held* names, in the order the pane lists it."""
    return [row.label for row in held.rows]


class TestThePickedEnvelopeIsSearched:
    """The rows found, by where the owner would put the charge."""

    def test_a_purchase_in_the_PICKED_envelope_counts(
        self, app, db, seed_user, charge, household,
    ):
        """No rule and no name: only the pick reaches the ``$50.00``."""
        review = review_set(a_scope(seed_user))
        assert review.creatable_line(charge.id).already_held is None, (
            "nothing but the pick may be what finds this row"
        )

        held = review.held_if_added(PurchaseCreation(
            line_id=charge.id, transaction_id=household.id,
        ))

        assert _labels(held) == ["Household: Target"]
        assert held.total == Decimal("-50.00")

    def test_the_RULES_envelope_is_still_searched_beside_it(
        self, app, db, seed_user, charge, groceries, household,
    ):
        """The rule files Food Lion in Groceries and the owner picks Household.

        A ``$61.00`` purchase waits in Groceries too, and moving the charge
        elsewhere does not make it any less likely to be that one.
        """
        a_purchase(seed_user, groceries, amount="61.00", description="Aldi")
        a_rule(seed_user, MERCHANT, template_id=groceries.template_id)

        held = review_set(a_scope(seed_user)).held_if_added(PurchaseCreation(
            line_id=charge.id, transaction_id=household.id,
        ))

        assert sorted(_labels(held)) == ["Groceries: Aldi", "Household: Target"]

    def test_the_rules_OWN_envelope_picked_finds_what_the_card_was_drawn_with(
        self, app, db, seed_user, charge, groceries, household,
    ):
        """Picking what was already selected changes nothing."""
        a_purchase(seed_user, groceries, amount="61.00", description="Aldi")
        a_rule(seed_user, MERCHANT, template_id=groceries.template_id)
        review = review_set(a_scope(seed_user))

        held = review.held_if_added(PurchaseCreation(
            line_id=charge.id, transaction_id=groceries.id,
        ))

        assert _labels(held) == ["Groceries: Aldi"]
        assert held.rows == review.creatable_line(charge.id).already_held.rows

    def test_a_NEW_envelope_holds_nothing_yet(
        self, app, db, seed_user, charge, household,
    ):
        """So nothing is found inside it."""
        held = review_set(a_scope(seed_user)).held_if_added(PurchaseCreation(
            line_id=charge.id,
            new_envelope=NewEnvelope(
                name="Household",
                category_id=seed_user["categories"]["Groceries"].id,
            ),
        ))

        assert held is None

    def test_a_ONE_OFF_envelope_to_be_PLACED_is_searched_by_its_definition(
        self, app, db, seed_user, charge,
    ):
        """The other arm names a definition and no row of it."""
        placed = a_one_off_envelope(seed_user)
        a_purchase(seed_user, placed, amount="50.00", description="Target")

        held = review_set(a_scope(seed_user)).held_if_added(PurchaseCreation(
            line_id=charge.id, template_id=placed.template_id,
        ))

        assert _labels(held) == ["Home Improvement: Target"]

    def test_an_envelope_the_pass_does_not_offer_adds_nothing(
        self, app, db, seed_user, charge, household,
    ):
        """An id no envelope here has; the door refuses such a pick by name."""
        held = review_set(a_scope(seed_user)).held_if_added(PurchaseCreation(
            line_id=charge.id, transaction_id=household.id + 1_000_000,
        ))

        assert held is None

    def test_a_line_ADD_may_not_file_has_no_answer(
        self, app, db, seed_user, charge, household,
    ):
        """A line id this pass holds no creatable line for."""
        review = review_set(a_scope(seed_user))

        assert review.creatable_line(charge.id + 1_000_000) is None
        assert review.held_if_added(PurchaseCreation(
            line_id=charge.id + 1_000_000, transaction_id=household.id,
        )) is None


class TestWhatCountsAsAnAnswer:
    """The box says something about the rows it was shown beside, and no others."""

    @pytest.fixture(name="held")
    def _held(self, app, db, seed_user, charge, household):
        """Two rows in the picked envelope: ``$50.00`` and ``$12.00``."""
        a_purchase(seed_user, household, amount="12.00", description="Kroger")
        held = review_set(a_scope(seed_user)).held_if_added(PurchaseCreation(
            line_id=charge.id, transaction_id=household.id,
        ))
        assert len(held.rows) == 2
        return held

    def test_every_row_answered_for_is_an_answer(self, held):
        """And answering for one more than is asked about still is."""
        both = frozenset(as_reviewed(row) for row in held.rows)

        assert held.is_answered_by(both)

    def test_ONE_row_left_out_is_not(self, held):
        """The owner was never asked about the second."""
        assert not held.is_answered_by(
            frozenset({as_reviewed(held.rows[0])}),
        )

    def test_nothing_ticked_is_not(self, held):
        """Every unticked card."""
        assert not held.is_answered_by(frozenset())

    def test_a_row_that_has_MOVED_since_is_not(self, held):
        """The same ids at another revision: what they answered about is gone."""
        first, second = (as_reviewed(row) for row in held.rows)
        moved = type(first)(
            kind=first.kind, row_id=first.row_id,
            cash_amount=first.cash_amount, version_id=first.version_id + 1,
        )

        assert not held.is_answered_by(frozenset({moved, second}))


class TestWhatTheBoxSays:
    """One opening per thing ADD would write."""

    @pytest.mark.parametrize(("act", "refund", "said"), [
        (AddAct.PURCHASE, False, "This is a separate purchase"),
        (AddAct.PURCHASE, True, "This is a separate refund"),
        (AddAct.INCOME, False, "This is separate income"),
        (AddAct.CARD_CREDIT, False, "This is a separate credit"),
    ])
    def test_it_names_what_would_be_written(self, act, refund, said):
        """A refund called a purchase is the wording this screen had to fix once."""
        add = AddTab(
            act=act, destinations=(), placement=None,
            records_a_refund=refund, income_category=None,
        )

        assert add.separate_words == said

    def test_every_act_has_words(self):
        """An act added later without them would raise on the page."""
        for act in AddAct:
            assert AddTab(
                act=act, destinations=(), placement=None,
                records_a_refund=False, income_category=None,
            ).separate_words
