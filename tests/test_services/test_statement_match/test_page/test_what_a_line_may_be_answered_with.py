"""What a line with no match offers: his envelopes, and what else it could be.

The Decisions of 2026-12-31: every envelope the line's paycheck has is a button, the open ones
first; *Another envelope* lists the ones he has made before that this paycheck has none of; and
a choice no door would take is left out, with one line for a reason he can act on.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.services import transaction_service
from app.services.pay_calendar import no_period_refusal
from app.services.statement_match import NEW_ENVELOPE, PurchaseCreation, place_token
from app.services.statement_match._came_back import FormEcho
from app.services.statement_match._choices import EnvelopeChoice
from app.services.statement_match._creations import NewEnvelope
from tests._empty import EMPTY_TUPLE
from tests._events import paid
from tests._filed_lines import a_one_off_envelope, add_purchase, an_envelope
from tests._ledger_rows import a_purchase, a_transaction
from tests._made_transfers import a_card
from tests._plans import a_plan, day_of
from tests._statement_rows import CARD_PAYMENT, a_bank_line, a_rule, an_import
from tests._test_helpers import a_later_period
from tests.test_services.test_statement_match._the_page import only_line, waiting


def _line(seed_user, *, amount="-31.34", account=None, **more):
    """One bank line at La Cocina."""
    line = a_bank_line(
        seed_user, an_import(seed_user, account), amount=amount, merchant="La Cocina",
        description="POINT OF SALE DEBIT (La Cocina)", **more,
    )
    db.session.commit()
    return line


def _adding(seed_user, **more):
    """What the one waiting line may be added as."""
    return only_line(seed_user, **more).choices.adding


class TestTheEnvelopesOfItsPaycheck:
    """Each is a button."""

    def test_open_ones_come_first_with_what_is_left(self, seed_user):
        """Pets has $500.00 less a $120.00 purchase left; Gas and Bills are closed over one."""
        gas, pets, bills, books = (
            an_envelope(seed_user, name) for name in ("Gas", "Pets", "Bills", "Books")
        )
        a_purchase(seed_user, pets, amount="120.00", description="Vet")
        for closed in (gas, bills):
            a_purchase(seed_user, closed, amount="40.00")
            transaction_service.settle_transaction(closed)
        _line(seed_user)

        assert _adding(seed_user).envelopes == (
            EnvelopeChoice(value=str(books.id), name="Books", left=Decimal("500.00")),
            EnvelopeChoice(value=str(pets.id), name="Pets", left=Decimal("380.00")),
            EnvelopeChoice(value=str(bills.id), name="Bills", is_closed=True),
            EnvelopeChoice(value=str(gas.id), name="Gas", is_closed=True),
        )

    def test_a_bill_is_no_place_for_a_purchase(self, seed_user):
        """Electricity takes a payment, not purchases."""
        a_plan(seed_user, "Electricity", "180.00")
        _line(seed_user)

        assert _adding(seed_user).envelopes == EMPTY_TUPLE


class TestAnotherEnvelope:
    """The ones he has made before that this paycheck has none of."""

    @pytest.fixture(name="next_paycheck")
    def _next_paycheck(self, seed_user):
        """The paycheck after the one his envelopes are in."""
        return a_later_period(seed_user)

    def test_lists_each_with_its_category(self, seed_user, next_paycheck):
        """Kobo is in the first paycheck and the line is in the second."""
        kobo = a_one_off_envelope(seed_user, name="Kobo")
        _line(seed_user, posted_on=next_paycheck.start_date)

        assert _adding(seed_user).elsewhere == (
            EnvelopeChoice(
                value=place_token(kobo.template_id), name="Kobo", is_new=True,
                category=seed_user["categories"]["Groceries"].display_name,
            ),
        )

    def test_lists_two_alike_once_and_keeps_the_newest(self, seed_user, next_paycheck):
        """He made *Kobo* twice; picking either would add the same envelope."""
        a_one_off_envelope(seed_user, name="Kobo")
        newer = a_one_off_envelope(seed_user, name="Kobo")
        _line(seed_user, posted_on=next_paycheck.start_date)

        assert [one.value for one in _adding(seed_user).elsewhere] == [
            place_token(newer.template_id),
        ]

    def test_tells_two_of_one_name_apart_by_category(self, seed_user, next_paycheck):
        """One filed under Groceries and one under Rent are two envelopes."""
        a_one_off_envelope(seed_user, name="Kobo")
        a_one_off_envelope(
            seed_user, name="Kobo", category=seed_user["categories"]["Rent"],
        )
        _line(seed_user, posted_on=next_paycheck.start_date)

        assert [one.category for one in _adding(seed_user).elsewhere] == sorted(
            seed_user["categories"][name].display_name for name in ("Groceries", "Rent")
        )

    def test_leaves_out_one_like_an_envelope_the_paycheck_has(self, seed_user):
        """Both Kobos are in the first paycheck, where the line is."""
        a_one_off_envelope(seed_user, name="Kobo")
        a_one_off_envelope(seed_user, name="Kobo")
        _line(seed_user)

        adding = _adding(seed_user)

        assert [one.name for one in adding.envelopes] == ["Kobo", "Kobo"]
        assert adding.elsewhere == EMPTY_TUPLE

    def test_leaves_out_one_like_it_that_only_another_paycheck_has(
        self, seed_user, next_paycheck,
    ):
        """He made Kobo twice and the second paycheck has one of them, which is a button there."""
        older, _newer = (a_one_off_envelope(seed_user, name="Kobo") for _ in range(2))
        add_purchase(seed_user, PurchaseCreation(
            line_id=_line(seed_user, posted_on=next_paycheck.start_date).id,
            template_id=older.template_id,
        ))
        _line(seed_user, posted_on=next_paycheck.start_date, amount="-12.00")

        adding = _adding(seed_user)

        assert [(one.name, one.is_new) for one in adding.envelopes] == [("Kobo", False)]
        assert adding.elsewhere == EMPTY_TUPLE

    def test_leaves_out_one_the_paycheck_has_closed_at_a_typed_amount(self, seed_user):
        """This one's Kobo takes nothing more, and the $31.34 may be in it already."""
        paid(a_one_off_envelope(seed_user, name="Kobo"), amount=Decimal("31.34"))
        _line(seed_user)

        adding = _adding(seed_user)

        assert (adding.envelopes, adding.elsewhere) == (EMPTY_TUPLE, EMPTY_TUPLE)

    def test_has_one_the_paycheck_has_only_cancelled(self, seed_user):
        """A cancelled Kobo holds no money, so a line may go beside it (step#6532)."""
        kobo = a_one_off_envelope(seed_user, name="Kobo")
        transaction_service.apply_requested_status(kobo, ref_cache.status_id(StatusEnum.CANCELLED))
        _line(seed_user)

        adding = _adding(seed_user)

        assert adding.envelopes == EMPTY_TUPLE
        assert [one.value for one in adding.elsewhere] == [place_token(kobo.template_id)]

    @pytest.mark.parametrize("names_it", [True, False])
    def test_leaves_out_one_like_the_stores_rules(self, seed_user, next_paycheck, names_it):
        """He made Kobo twice, and the rule's button puts one of them here.

        The rule names the older, or says *a new envelope called Kobo*, which is one he has.
        """
        older, _newer = (a_one_off_envelope(seed_user, name="Kobo") for _ in range(2))
        says = {"template_id": older.template_id} if names_it else {
            "envelope_name": "Kobo", "category_id": seed_user["categories"]["Groceries"].id,
        }
        a_rule(seed_user, "La Cocina", **says)
        _line(seed_user, posted_on=next_paycheck.start_date)

        adding = _adding(seed_user)

        assert [(one.name, one.is_new) for one in adding.envelopes] == [("Kobo", True)]
        assert adding.elsewhere == EMPTY_TUPLE


class TestAStoresRule:
    """Its envelope is the first button."""

    def test_comes_before_the_open_ones(self, seed_user):
        """Books is first by name; the rule says Pets."""
        an_envelope(seed_user, "Books")
        pets = an_envelope(seed_user, "Pets")
        a_rule(seed_user, "La Cocina", template_id=pets.template_id)
        _line(seed_user)

        assert [one.name for one in _adding(seed_user).envelopes] == ["Pets", "Books"]

    def test_naming_an_envelope_the_paycheck_has_none_of_offers_it_as_new(self, seed_user):
        """A new envelope called Eating Out, before the ones he has."""
        an_envelope(seed_user, "Books")
        a_rule(
            seed_user, "La Cocina", envelope_name="Eating Out",
            category_id=seed_user["categories"]["Groceries"].id,
        )
        _line(seed_user)

        first, *rest = _adding(seed_user).envelopes

        assert first == EnvelopeChoice(
            value=NEW_ENVELOPE, name="Eating Out", is_new=True,
            makes=NewEnvelope(
                name="Eating Out", category_id=seed_user["categories"]["Groceries"].id,
            ),
        )
        assert [one.name for one in rest] == ["Books"]

    def test_that_could_not_be_followed_says_why(self, seed_user):
        """It names Pets, a repeating one, and the line's paycheck has none."""
        pets = an_envelope(seed_user, "Pets")
        a_rule(seed_user, "La Cocina", template_id=pets.template_id)
        _line(seed_user, posted_on=a_later_period(seed_user).start_date)

        (why,) = only_line(seed_user).choices.reasons

        assert why.startswith("You file La Cocina in Pets, and this pay period has none")


class TestWhatCannotBeAdded:
    """The choice is left out and the reason is one line."""

    def test_a_store_he_said_is_never_a_purchase(self, seed_user):
        """It may still be matched, or put aside, and the reason leads to his answer."""
        an_envelope(seed_user)
        a_rule(seed_user, "La Cocina")
        _line(seed_user)

        choices = only_line(seed_user).choices

        assert choices.adding is None
        assert choices.may_skip
        assert choices.reasons == (
            "You have said La Cocina is never a purchase, so nothing can record it as one.",
        )
        assert choices.answer_door is not None

    def test_nothing_of_his_to_match_leaves_that_choice_out(self, seed_user):
        """He has no item at all, so *On my grid already* would open on nothing."""
        _line(seed_user)

        choices = only_line(seed_user).choices

        assert not choices.on_the_grid
        assert choices.reasons == EMPTY_TUPLE

    def test_a_purchase_the_bank_dates_after_it_took_the_money(self, seed_user):
        """N-325: made Jan 9 and posted Jan 8, so it is no purchase, and it still needs him.

        It may be an item he has, which is why it is not put aside for him.
        """
        a_purchase(seed_user, an_envelope(seed_user), amount="812.55")
        posted = day_of(seed_user, 3)
        _line(seed_user, posted_on=posted, transaction_on=posted + timedelta(days=1))

        (line,) = waiting(seed_user).unanswered

        assert line.choices.adding is None
        assert line.choices.on_the_grid
        (why,) = line.choices.reasons
        assert "before it was spent" in why

    def test_a_purchase_made_before_his_first_paycheck(self, seed_user):
        """R-HW: posted on the day the paycheck starts, made three days before it.

        The reason is the one the door would refuse it with.
        """
        an_envelope(seed_user)
        starts = day_of(seed_user, 0)
        made = starts - timedelta(days=3)
        _line(seed_user, posted_on=starts, transaction_on=made)

        choices = only_line(seed_user).choices

        assert choices.adding is None
        assert choices.reasons == (no_period_refusal(made, "this purchase"),)

    def test_no_other_account_leaves_transfer_out(self, seed_user):
        """Checking is his only account, until there is a card."""
        _line(seed_user)
        assert only_line(seed_user).choices.transfer is None

        card = a_card(seed_user)

        (other,) = only_line(seed_user).choices.transfer.accounts
        assert other.account_id == card.id


@pytest.mark.parametrize("filed_as", [None, CARD_PAYMENT], ids=["a purchase", "a card payment"])
def test_a_day_with_too_many_items_is_said_once(seed_user, filed_as):
    """33 paid items on the line's day are too many to look for several that add up to it.

    A line under *Paid to another account of yours* says it too, beside its heading (R-HB).
    """
    an_envelope(seed_user)
    for number in range(33):
        a_transaction(
            seed_user, name=f"Bill {number}", amount=f"{number + 111}.00",
            status=StatusEnum.DONE, settled_on=day_of(seed_user, 2),
        )
    _line(seed_user, posted_on=day_of(seed_user, 2), source_category=filed_as)

    line = only_line(seed_user)

    assert line.choices.pays_another is (filed_as is not None)
    (why,) = line.choices.reasons
    assert why.count("too many of your items fall on") == 1


def test_a_line_whose_match_he_turns_down_offers_his_envelopes_too(seed_user):
    """It offers what every line does, so No has somewhere to go.

    A $31.34 bill is suggested, and Groceries is there for a No.
    """
    a_plan(seed_user, "Dinner out", "31.34")
    an_envelope(seed_user)
    _line(seed_user)

    line = only_line(seed_user)

    assert [row.name for row in line.suggested.proposal.rows] == ["Dinner out"]
    assert [one.name for one in line.choices.adding.envelopes] == ["Groceries"]
    assert line.choices.may_skip


def test_an_add_that_came_back_opens_on_the_envelope_he_pressed(seed_user):
    """What he picked is still picked.

    Pets, though the page would have opened on none.
    """
    an_envelope(seed_user, "Books")
    pets = an_envelope(seed_user, "Pets")
    line = _line(seed_user, posted_on=day_of(seed_user, 2))
    refused = PurchaseCreation(line_id=line.id, transaction_id=pets.id)

    came_back = only_line(seed_user, echo=FormEcho(
        refused_adds=(refused,), reasons={line.id: "Look at these first."},
    ))

    assert came_back.choices.adding.tab.chosen == str(pets.id)
    assert came_back.refusal == "Look at these first."
