"""The line of an ADD the last press refused, drawn again as its owner left it.

Card step#4856, ruling **bank_import:R-BI3**.  What refuses one is
``test_what_add_refuses``; what a browser then submits is
``test_the_reconcile_page/test_could_it_be_one_of_these.py``.  These cases are
the answer in between: which lines come back, and where a refused ADD is aimed
once the press that refused it has changed the envelopes.
"""

from datetime import timedelta

import pytest

from app.extensions import db
from app.models.transaction import Transaction
from app.services.statement_match import (
    Consent,
    FormEcho,
    IncomeCreation,
    NewEnvelope,
    PurchaseCreation,
    ReviewedBatch,
    apply_reviewed,
    refusal_reasons,
    refused_adds,
    review_set,
)
from app.services.statement_match._waiting import Standing
from tests._filed_lines import a_one_off_envelope, an_envelope, answered
from tests._ledger_rows import a_purchase
from tests._review_pass import a_scope, as_shown
from tests._statement_rows import a_bank_line, a_rule, an_import
from tests._test_helpers import a_later_period, create_account_of_type

from ._the_page import waiting

MERCHANT = "Food Lion"


@pytest.fixture(name="statement")
def _statement(seed_user):
    """The import the charges came in."""
    return an_import(seed_user)


def _a_charge(seed_user, statement, *, day=None, sequence=0, amount="-54.12",
              merchant=MERCHANT):
    """Stage one bank line on *day*, or the first paycheck's first."""
    return a_bank_line(
        seed_user, statement, amount=amount, merchant=merchant,
        posted_on=day or seed_user["bootstrap_period"].start_date,
        sequence_in_group=sequence,
        description=f"POINT OF SALE DEBIT L340 ({merchant})",
    )


def _press(seed_user, *creations, incomes=()):
    """Apply one ticked pass and return what the next page is told of it."""
    batch = ReviewedBatch(
        transfers=(),
        consent=Consent.TICKED, matches=(), skips=(),
        creations=creations, incomes=tuple(incomes),
    )
    outcome = apply_reviewed(batch, a_scope(seed_user))
    return outcome, FormEcho(
        refused_adds=refused_adds(batch, outcome), reasons=refusal_reasons(outcome),
    )


def _drawn(seed_user, line, echo=FormEcho()):
    """Return *line* as the page draws it after that press, or after none."""
    [drawn] = [
        one for one in waiting(seed_user, echo=echo).lines if one.line.line_id == line.id
    ]
    return drawn


def _tab(seed_user, line, echo):
    """Return what *line*'s controls open on after that press."""
    return _drawn(seed_user, line, echo).choices.adding.tab


def _groceries_named(seed_user, name="Lowe's runs"):
    """Return a new envelope of that name, under Groceries."""
    return NewEnvelope(
        name=name, category_id=seed_user["categories"]["Groceries"].id,
    )


class TestWhichLinesComeBack:
    """The refused ADD's, and no other."""

    def test_the_refused_line_is_open_on_what_he_picked_and_what_refused_it(
        self, seed_user, statement,
    ):
        """A rule names Groceries; the owner had picked Pets.

        The rows listed are what the press was refused over, and the pick is
        what the owner made.
        """
        groceries = an_envelope(seed_user)
        pets = an_envelope(seed_user, name="Pets")
        a_purchase(seed_user, pets, amount="50.00", description="Target")
        a_rule(seed_user, MERCHANT, template_id=groceries.template_id)
        line = _a_charge(seed_user, statement)
        fresh = _drawn(seed_user, line)
        assert (fresh.is_open, fresh.choices.adding.already_held) == (False, None)

        outcome, echo = _press(seed_user, PurchaseCreation(
            line_id=line.id, transaction_id=pets.id,
            reviewed_line=as_shown(line),
        ))
        drawn = _drawn(seed_user, line, echo)

        assert outcome.refused_count == 1
        assert drawn.is_open
        assert drawn.choices.adding.tab.chosen == str(pets.id)
        assert [row.label for row in drawn.choices.adding.already_held.rows] == [
            "Pets: Target",
        ]

    def test_it_keeps_his_pick_where_nothing_is_held_either(self, seed_user, statement):
        """Refused for its day alone, with the owner's own pick and not the rule's."""
        groceries = an_envelope(seed_user)
        pets = an_envelope(seed_user, name="Pets")
        a_rule(seed_user, MERCHANT, template_id=groceries.template_id)
        line = _a_charge(seed_user, statement)

        _, echo = _press(seed_user, PurchaseCreation(
            line_id=line.id, transaction_id=pets.id,
        ))
        drawn = _drawn(seed_user, line, echo)

        assert drawn.is_open
        assert drawn.choices.adding.already_held is None
        assert drawn.choices.adding.tab.chosen == str(pets.id)

    def test_a_line_nobody_pressed_does_not(self, seed_user, statement):
        """Beside one that was refused, on the same page."""
        groceries = an_envelope(seed_user)
        a_purchase(seed_user, groceries, amount="50.00", description=MERCHANT)
        pressed = _a_charge(seed_user, statement)
        other = _a_charge(
            seed_user, statement, sequence=1, amount="-9.00", merchant="Aldi",
        )

        _, echo = _press(seed_user, PurchaseCreation(
            line_id=pressed.id, transaction_id=groceries.id,
            reviewed_line=as_shown(pressed),
        ))

        assert _tab(seed_user, pressed, echo).refused is not None
        assert _tab(seed_user, other, echo).refused is None
        assert _drawn(seed_user, other, echo).refusal is None

    def test_a_line_nothing_may_add_is_drawn_as_it_was(self, seed_user, statement):
        """No paycheck holds the day, so there is no ADD to go back to: only the reason."""
        groceries = an_envelope(seed_user)
        line = _a_charge(
            seed_user, statement,
            day=seed_user["bootstrap_period"].start_date + timedelta(days=4000),
        )

        outcome, echo = _press(seed_user, PurchaseCreation(
            line_id=line.id, transaction_id=groceries.id,
            reviewed_line=as_shown(line),
        ))
        drawn = _drawn(seed_user, line, echo)

        assert outcome.refused_count == 1
        assert echo.refused_adds, "the echo names it, and the line declines"
        assert drawn.refusal is not None
        assert drawn.choices == _drawn(seed_user, line).choices
        assert drawn.choices.adding is None

    def test_a_line_that_is_now_the_other_doors_is_drawn_as_that(self, seed_user, statement):
        """Pressed as income; since then its merchant was answered for.

        Money from a merchant whose spending has a home is a refund, so it
        goes in an envelope, and an income ADD is nothing it can draw.
        """
        groceries = an_envelope(seed_user)
        line = _a_charge(seed_user, statement, amount="20.00")
        a_rule(seed_user, MERCHANT, template_id=groceries.template_id)

        outcome, echo = _press(seed_user, incomes=(
            IncomeCreation(line_id=line.id, reviewed_line=as_shown(line)),
        ))
        adding = _drawn(seed_user, line, echo).choices.adding

        assert outcome.refused_count == 1
        assert adding.tab.refused is None
        assert adding.tab.records_a_purchase
        assert [one.name for one in adding.envelopes] == ["Groceries"]

    def test_a_line_the_app_now_suggests_an_item_for_says_so(self, seed_user, statement):
        """What the refusal told the owner to do is what the line offers, with its reason."""
        groceries = an_envelope(seed_user)
        line = _a_charge(seed_user, statement)
        [sent] = answered(a_scope(seed_user), PurchaseCreation(
            line_id=line.id, transaction_id=groceries.id,
        ))
        a_purchase(seed_user, groceries, amount="54.12", description=MERCHANT)

        _, echo = _press(seed_user, sent)
        drawn = _drawn(seed_user, line, echo)

        assert [row.name for row in drawn.suggested.proposal.rows] == [f"Groceries: {MERCHANT}"]
        assert drawn.standing is Standing.ALONE
        assert drawn.refusal == echo.reasons[line.id]


class TestWhereARefusedAddIsAimedNow:
    """Pressed again as it stands, it must join what its own press just made."""

    @staticmethod
    def _names(name):
        """Return how many rows the owner has called *name*."""
        return db.session.query(Transaction).filter_by(name=name).count()

    def _one_of_two(self, seed_user, statement, answer, *, days=0):
        """Press two charges under *answer*; the second is refused.

        Returns:
            ``(first, second, echo)``.
        """
        pets = an_envelope(seed_user, name="Pets")
        a_purchase(
            seed_user, pets, amount="50.00", description=MERCHANT,
        )
        first = _a_charge(seed_user, statement, merchant="Lowe's")
        second = _a_charge(
            seed_user, statement, sequence=1,
            day=seed_user["bootstrap_period"].start_date
            + timedelta(days=days),
        )
        outcome, echo = _press(seed_user, *(
            PurchaseCreation(
                line_id=line.id, reviewed_line=as_shown(line), **answer,
            )
            for line in (first, second)
        ))
        assert [item.line_ids for item in outcome.applied] == [(first.id,)]
        assert [item.line_ids for item in outcome.refused] == [(second.id,)]
        return first, second, echo

    def test_a_new_envelope_the_press_made_is_what_it_is_aimed_at(self, seed_user, statement):
        """And saying it is separate and pressing again makes no second one."""
        wanted = _groceries_named(seed_user)
        _, second, echo = self._one_of_two(
            seed_user, statement, {"new_envelope": wanted},
        )
        made = db.session.query(Transaction).filter_by(name=wanted.name).one()

        chosen = _tab(seed_user, second, echo).chosen

        assert chosen == str(made.id)
        [again] = answered(a_scope(seed_user), PurchaseCreation(
            line_id=second.id, transaction_id=int(chosen),
        ))
        assert _press(seed_user, again)[0].recorded_count == 1
        assert self._names(wanted.name) == 1

    @pytest.fixture(name="another_shop", params=["another category", "another account"])
    def _another_shop(self, seed_user, request):
        """A one-off envelope called Shop that is not the Shop, Rent, on Checking he typed.

        One is filed under Groceries.  The other is under Rent and on Savings, where a new
        envelope for a Checking line does not go (step#5116).
        """
        if request.param == "another category":
            return a_one_off_envelope(seed_user, name="Shop")
        return a_one_off_envelope(
            seed_user, name="Shop", category=seed_user["categories"]["Rent"],
            account=create_account_of_type(seed_user, db.session, "Savings", "Rainy Day"),
        )

    @pytest.mark.usefixtures("another_shop")
    def test_a_new_envelope_nothing_made_comes_back_as_it_was_typed(self, seed_user, statement):
        """The Shop this paycheck holds is another budget line."""
        rent = seed_user["categories"]["Rent"].id
        pets = an_envelope(seed_user, name="Pets")
        a_purchase(seed_user, pets, amount="50.00", description=MERCHANT)
        line = _a_charge(seed_user, statement)
        wanted = NewEnvelope(name="Shop", category_id=rent)

        _, echo = _press(seed_user, PurchaseCreation(
            line_id=line.id, new_envelope=wanted, reviewed_line=as_shown(line),
        ))
        add = _tab(seed_user, line, echo)

        assert add.opens_on_a_new_envelope
        assert add.new_envelope == wanted

    def test_nor_is_it_the_rules_one_off_of_that_name(
        self, seed_user, statement, another_shop,
    ):
        """The rule places a Shop that is not the one typed.

        This paycheck holds no row of the rule's Shop, so the rule's answer is
        the definition itself and not a row on offer.  Set to that, the line
        would file the charge in the rule's Shop at the next press.
        """
        later = a_later_period(seed_user)
        a_rule(seed_user, MERCHANT, template_id=another_shop.template_id)
        a_purchase(
            seed_user, an_envelope(seed_user, name="Pets"),
            amount="50.00", description=MERCHANT,
            purchased_on=later.start_date,
        )
        line = _a_charge(seed_user, statement, day=later.start_date)
        wanted = NewEnvelope(
            name="Shop", category_id=seed_user["categories"]["Rent"].id,
        )

        outcome, echo = _press(seed_user, PurchaseCreation(
            line_id=line.id, new_envelope=wanted, reviewed_line=as_shown(line),
        ))
        add = _tab(seed_user, line, echo)

        assert outcome.refused_count == 1
        assert add.placement.places, "the rule still offers its own Shop"
        assert add.opens_on_a_new_envelope
        assert add.new_envelope == wanted

    def test_a_one_off_the_press_placed_is_the_row_it_placed(self, seed_user, statement):
        """Asked for by its definition, whose one row per paycheck now stands."""
        later = a_later_period(seed_user)
        definition = a_one_off_envelope(seed_user, name="Garden").template_id
        for merchant in (MERCHANT, "Lowe's"):
            a_rule(seed_user, merchant, template_id=definition)
        a_purchase(
            seed_user, an_envelope(seed_user, name="Pets"),
            amount="50.00", description=MERCHANT,
            purchased_on=later.start_date - timedelta(days=1),
        )
        first, second = (
            _a_charge(
                seed_user, statement, day=later.start_date,
                sequence=sequence, merchant=merchant,
            )
            for sequence, merchant in enumerate(("Lowe's", MERCHANT))
        )
        outcome, echo = _press(seed_user, *(
            PurchaseCreation(
                line_id=line.id, template_id=definition,
                reviewed_line=as_shown(line),
            )
            for line in (first, second)
        ))
        assert outcome.refused_count == 1, outcome.applied
        [placed] = db.session.query(Transaction).filter_by(
            template_id=definition, pay_period_id=later.id,
        )

        assert _tab(seed_user, second, echo).chosen == str(placed.id)

    def test_a_rules_new_envelope_made_in_another_paycheck_is_placed(self, seed_user, statement):
        """The first charge made the definition, so the second needs its row.

        Food Lion's rule asks for a new envelope.  Its first charge makes it in
        one paycheck, and the rule names that definition from then on; the
        second is in the next paycheck, which holds no row of it yet.
        """
        later = a_later_period(seed_user)
        wanted = _groceries_named(seed_user, "Food Lion runs")
        a_rule(
            seed_user, MERCHANT, envelope_name=wanted.name,
            category_id=wanted.category_id,
        )
        first = _a_charge(seed_user, statement, amount="-20.00")
        second = _a_charge(seed_user, statement, day=later.start_date)
        # Within two weeks of the second charge and not of the first, so only
        # the second is asked about.
        a_purchase(
            seed_user, an_envelope(seed_user, name="Pets"),
            amount="50.00", description=MERCHANT,
            purchased_on=later.start_date + timedelta(days=1),
        )
        outcome, echo = _press(seed_user, *(
            PurchaseCreation(
                line_id=line.id, new_envelope=wanted,
                reviewed_line=as_shown(line),
            )
            for line in (first, second)
        ))
        assert [item.line_ids for item in outcome.refused] == [(second.id,)]

        add = _tab(seed_user, second, echo)

        assert add.placement.places
        assert add.chosen == add.placement.select_value
        assert not add.opens_on_a_new_envelope


class TestOneSpellingOfWhatTheControlHolds:
    """A suggestion and a submission of it must open the control on one option."""

    @pytest.mark.parametrize("answer", ["recurring", "one-off", "new"])
    def test_a_submitted_add_spells_its_option_as_the_suggestion_does(
        self, seed_user, statement, answer,
    ):
        """All three arms a purchase can be filed under."""
        # The one-off's own row is in the first paycheck, so only a charge in
        # the next one is a row to place.
        day = seed_user["bootstrap_period"].start_date
        if answer == "recurring":
            a_rule(
                seed_user, MERCHANT,
                template_id=an_envelope(seed_user).template_id,
            )
        elif answer == "one-off":
            day = a_later_period(seed_user).start_date
            a_rule(
                seed_user, MERCHANT,
                template_id=a_one_off_envelope(seed_user).template_id,
            )
        else:
            a_rule(
                seed_user, MERCHANT, envelope_name="Food Lion runs",
                category_id=seed_user["categories"]["Groceries"].id,
            )
        line = _a_charge(seed_user, statement, day=day)

        item = review_set(a_scope(seed_user)).creatable_line(line.id)

        assert item.placement.names_a_home, item.placement
        assert (
            item.placement.creation_for(line.id).select_value
            == item.placement.select_value
        )
