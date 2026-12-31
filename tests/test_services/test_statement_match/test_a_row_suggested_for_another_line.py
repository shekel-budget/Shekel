"""One store's purchase, suggested for another store's charge.

Ruling#5151, step#4856.  An exact figure is paired on the amount and the day
alone, so a ``$50.00`` Shell charge takes the ``$50.00`` purchase written down
for Food Lion.  The ``$54.12`` Food Lion charge was then told nothing, its
MATCH pane could not show the row, and recording it left ``$104.12`` on the
books for one ``$54.12`` shop.

**What each case below pins:**

* the row counts for the line whose merchant it names, whether or not a rule
  reaches that line, and a rule then files nothing by itself;
* it counts by the NAME alone: not by the envelope it is in, not where it names
  both stores, and not beyond the day window, which for a plan is measured
  from its whole paycheck (ruling#7803);
* that line's MATCH pane offers it, in the pass's own order, and MATCH opens on
  it alone.

Every case runs the real pass, and states first that the suggestion it is about
was made.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.services.statement_match import (
    MatchCandidates,
    RowKind,
    Verb,
    review_set,
    DAY_WINDOW,
)
from app.services.statement_match._card_sections import (
    to_explain_sections,
)
from tests._empty import EMPTY_TUPLE
from tests._filed_lines import an_envelope
from tests._ledger_rows import a_purchase, a_transaction
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, a_rule, an_import
from tests._test_helpers import a_later_period


MERCHANT = "Food Lion"


def _two_charges(seed_user, *, days_apart=0, other="Shell"):
    """Stage a ``$50.00`` charge at *other* and a ``$54.12`` one at Food Lion.

    Args:
        seed_user: The seeded user bundle.
        days_apart: How many days after the first the second posted.
        other: The first charge's merchant.

    Returns:
        ``(other's line, Food Lion's line)``.
    """
    statement = an_import(seed_user)
    day = seed_user["bootstrap_period"].start_date
    return tuple(
        a_bank_line(
            seed_user, statement, amount=amount, merchant=merchant,
            posted_on=posted_on, sequence_in_group=sequence,
            description=f"POINT OF SALE DEBIT L340 ({merchant})",
        )
        for sequence, (amount, merchant, posted_on) in enumerate([
            ("-50.00", other, day),
            ("-54.12", MERCHANT, day + timedelta(days=days_apart)),
        ])
    )


def _the_line(seed_user, line, *, taken_by, row_id):
    """Return the pass, and *line* in it, having checked the premise.

    Args:
        seed_user: The seeded user bundle.
        line: The charge that is asked about.
        taken_by: The other charge.
        row_id: The purchase or bill the other charge must be suggested for.

    Returns:
        ``(review, creatable line)``.
    """
    review = review_set(a_scope(seed_user))
    [proposal] = [
        proposal for proposal in review.proposals
        if proposal.line.line_id == taken_by.id
    ]
    assert [one.row_id for one in proposal.rows] == [row_id], (
        "the case is about a row the other charge took"
    )
    [item] = [
        item for item in review.creatable if item.line.line_id == line.id
    ]
    return review, item


class TestTheRowCountsForTheStoreItNames:
    """The mix-up itself."""

    def test_a_charge_no_rule_reaches_is_told_of_it(self, seed_user):
        """The row, its figure, and which line the app suggested it for."""
        logged = a_purchase(
            seed_user, an_envelope(seed_user), amount="50.00",
            description=MERCHANT,
        )
        shell, food_lion = _two_charges(seed_user)

        _, item = _the_line(seed_user, food_lion, taken_by=shell, row_id=logged.ref)
        held = item.already_held

        assert held is not None
        assert [row.row_id for row in held.rows] == [logged.ref]
        assert held.named_for_merchant == EMPTY_TUPLE
        assert held.inside_destination == EMPTY_TUPLE
        assert held.total == Decimal("-50.00")
        assert held.suggested_for(held.rows[0]).line_id == shell.id

    def test_a_rule_does_not_file_the_charge_beside_it(self, seed_user):
        """`$54.12` filed beside `$50.00` is `$104.12` for one shop.

        The sentence says the owner has matched the row to nothing, and not
        that no line explains it: the page is showing a line that would.
        """
        groceries = an_envelope(seed_user)
        logged = a_purchase(
            seed_user, groceries, amount="50.00", description=MERCHANT,
        )
        a_rule(seed_user, MERCHANT, template_id=groceries.template_id)
        shell, food_lion = _two_charges(seed_user)

        _, item = _the_line(seed_user, food_lion, taken_by=shell, row_id=logged.ref)

        assert item.verdict.withheld == (
            "your records already hold $50.00 leaving that you have matched "
            "to no bank line, named for Food Lion but suggested for another "
            "line, so recording it automatically could count the same money "
            "twice"
        )

    def test_it_is_counted_beside_a_row_nothing_explains(self, seed_user):
        """`$50.00` suggested away and `$51.00` still free: `$101.00`, two
        rows, each once, and only the first says whose suggestion it is."""
        groceries = an_envelope(seed_user)
        logged = a_purchase(
            seed_user, groceries, amount="50.00", description=MERCHANT,
        )
        free = a_purchase(
            seed_user, groceries, amount="51.00", description=MERCHANT,
        )
        shell, food_lion = _two_charges(seed_user)

        _, item = _the_line(seed_user, food_lion, taken_by=shell, row_id=logged.ref)
        held = item.already_held

        assert [row.row_id for row in held.rows] == [free.ref, logged.ref]
        assert held.total == Decimal("-101.00")
        assert held.suggested_for(held.rows[0]) is None
        assert held.suggested_for(held.rows[1]).line_id == shell.id


class TestOnlyTheNameTakesARowBack:
    """Each way a suggested row is left where the suggestion put it."""

    def test_a_row_that_names_neither_store_is_left(self, seed_user):
        """``weekly shop`` in the rule's own envelope: the exact figure is the
        better evidence, and the envelope holds every store's purchases."""
        groceries = an_envelope(seed_user)
        logged = a_purchase(
            seed_user, groceries, amount="50.00", description="weekly shop",
        )
        a_rule(seed_user, MERCHANT, template_id=groceries.template_id)
        shell, food_lion = _two_charges(seed_user)

        _, item = _the_line(seed_user, food_lion, taken_by=shell, row_id=logged.ref)

        assert item.already_held is None

    def test_a_row_that_names_both_lines_is_left(self, seed_user):
        """Two swipes at one store on one day: the first matched the figure."""
        logged = a_purchase(
            seed_user, an_envelope(seed_user), amount="50.00",
            description=MERCHANT,
        )
        first, second = _two_charges(seed_user, other=MERCHANT)

        _, item = _the_line(seed_user, second, taken_by=first, row_id=logged.ref)

        assert item.already_held is None

    @pytest.mark.parametrize("days_apart, counts", [
        (DAY_WINDOW, True), (DAY_WINDOW + 1, False),
    ])
    def test_a_row_beyond_the_window_is_left(self, seed_user, days_apart, counts):
        """The purchase is on the first day; Food Lion posted 14 or 15 later."""
        a_later_period(seed_user)
        logged = a_purchase(
            seed_user, an_envelope(seed_user), amount="50.00",
            description=MERCHANT,
            purchased_on=seed_user["bootstrap_period"].start_date,
        )
        shell, food_lion = _two_charges(seed_user, days_apart=days_apart)

        _, item = _the_line(seed_user, food_lion, taken_by=shell, row_id=logged.ref)

        assert (item.already_held is not None) is counts

    def test_a_plan_the_statements_do_not_reach_counts_by_its_name(self, seed_user):
        """**ruling#7803**: next paycheck's bill, suggested for the other charge.

        Both charges posted on this paycheck's first day, the last the
        recorded statements reach, and the bill opens fourteen days on.  Near
        enough to be suggested to Shell on its exact figure, so near enough
        to be asked of Food Lion, whose name it has: one $50.00 bill.
        """
        bill = a_transaction(
            seed_user, name=MERCHANT, amount="50.00",
            period=a_later_period(seed_user),
        )
        shell, food_lion = _two_charges(seed_user)

        review, item = _the_line(
            seed_user, food_lion, taken_by=shell, row_id=bill.id,
        )

        assert [row.row_id for row in item.already_held.rows] == [bill.id]
        assert item.already_held.total == Decimal("-50.00")
        assert [held.row.row_id for held in review.held_rows.rows] == [bill.id]


class TestTheMatchPaneOffersIt:
    """Where the warning sends the owner."""

    def test_the_line_it_names_may_take_it_and_the_search_finds_it(self, seed_user):
        """In the pass's own order, beside the rows nothing explains."""
        groceries = an_envelope(seed_user)
        logged = a_purchase(
            seed_user, groceries, amount="50.00", description=MERCHANT,
        )
        free = a_purchase(
            seed_user, groceries, amount="17.25", description="Kroger",
        )
        shell, food_lion = _two_charges(seed_user)
        review, item = _the_line(
            seed_user, food_lion, taken_by=shell, row_id=logged.ref,
        )

        offered = MatchCandidates.of(a_scope(seed_user), review, item.line)

        purchases = [
            row.row_id for row in offered.in_period
            if row.kind is RowKind.PURCHASE
        ]
        assert purchases == [
            held.row.row_id for held in review.held_rows.rows
            if held.row.kind is RowKind.PURCHASE
        ]
        assert set(purchases) == {logged.ref, free.ref}
        assert [row.row_id for row in offered.matching("50.00")] == [logged.ref]

    def test_the_line_it_was_suggested_for_is_not_offered_it_again(self, seed_user):
        """Its own pane draws the row ticked, from the suggestion."""
        logged = a_purchase(
            seed_user, an_envelope(seed_user), amount="50.00",
            description=MERCHANT,
        )
        shell, food_lion = _two_charges(seed_user)
        review, _ = _the_line(
            seed_user, food_lion, taken_by=shell, row_id=logged.ref,
        )

        offered = MatchCandidates.of(
            a_scope(seed_user), review,
            review.card_subject(shell.id).line,
        )

        assert logged.ref not in {
            row.row_id for row in offered.every
            if row.kind is RowKind.PURCHASE
        }

    def test_match_is_open_on_that_row_alone(self, seed_user):
        """A bill is the only row the account holds, and Shell's charge took
        it.  Food Lion's card was told there was nothing to match against."""
        bill = a_transaction(seed_user, name=MERCHANT, amount="50.00")
        shell, food_lion = _two_charges(seed_user)
        review, _ = _the_line(seed_user, food_lion, taken_by=shell, row_id=bill.id)
        assert review.held_rows.unexplained == EMPTY_TUPLE

        [card] = [
            card for section in to_explain_sections(review)
            for card in section.cards if card.line.line_id == food_lion.id
        ]

        assert card.panel.offer_for(Verb.MATCH).is_open
