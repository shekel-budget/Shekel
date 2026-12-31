"""A line the books cannot hold is not offered: the comparison, the review pass, what the screen
says instead, the badge.
"""

from datetime import date, timedelta
from decimal import Decimal

from app.extensions import db
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import books_hold
from app.services.statement_match import awaiting_review_count, reconcile_page, review_set
from tests._empty import EMPTY_TUPLE
from tests._ledger_rows import a_transaction
from tests._review_pass import a_scope
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import a_later_period, create_account_via_service

from ._helpers import (
    _books_open_on,
    _the_calendars_first_day,
    _an_account_opening_inside_the_calendar,
)


class TestTheComparisonItself:
    """``books_hold`` -- the one test every refusal in the boundary asks."""

    def test_a_day_after_the_books_open_is_held(self):
        """Money that moved after the opening is outside it, so recordable."""
        assert books_hold(date(2026, 3, 26), date(2026, 3, 27)) is True

    def test_the_day_the_books_open_is_not(self):
        """FIRING CONTROL for ruling R-HG's ruled half.

        The opening equity is the CLOSING balance for its own day, so a
        movement dated ON it is already inside the figure.  R-HG weighed the
        start-of-day reading and rejected it; a ``>=`` written for a ``>``
        would re-open finding **N-378** for every same-day row, and this is
        not a hypothetical boundary -- the developer's own Checking opens on
        the pay calendar's first day and four real lines post that day.
        """
        assert books_hold(date(2026, 3, 26), date(2026, 3, 26)) is False

    def test_a_day_before_the_books_open_is_not(self):
        """The unambiguous side, kept so the boundary case has a neighbour."""
        assert books_hold(date(2026, 3, 26), date(2026, 3, 25)) is False


class TestTheReviewPassStopsOfferingIt:
    """The OFFER half: such a line reaches no list the screen draws from."""

    def test_an_outflow_on_the_books_day_is_not_creatable(self, seed_user):
        """FIRING CONTROL: this is the `-$108.87` Amazon line's shape.

        Before this step it sat in ``creatable`` with ``withheld=None``, so
        the screen rendered a live destination chooser and the door refused
        the submission it invited.
        """
        day = _the_calendars_first_day(seed_user)
        a_bank_line(seed_user, an_import(seed_user), posted_on=day)

        review = review_set(a_scope(seed_user))

        assert not [item.line.line_id for item in review.creatable]
        assert not [line.line_id for line in review.unmatched]

    def test_an_inflow_on_the_books_day_is_not_recordable(self, seed_user):
        """FIRING CONTROL: the `$2,573.42` payroll deposit's shape.

        The inflow arm is a separate list with a separate door, so a fix that
        only narrowed the outflow list would leave the larger figure offered.
        """
        day = _the_calendars_first_day(seed_user)
        a_bank_line(
            seed_user, an_import(seed_user), amount="2573.42", posted_on=day,
        )

        review = review_set(a_scope(seed_user))

        assert not [item.line.line_id for item in review.recordable_inflows]

    def test_no_proposal_is_made_for_it(self, seed_user):
        """FIRING CONTROL, and the worst of the three exposures.

        Two of the four lines Checking's books cannot hold were proposals the
        app made itself -- and the screen offers a one-click sweep over every
        proposal in a risk class, so the owner would accept them without ever
        reading the line.  The row here is priced to the line's own figure so
        the proposer would certainly pair the two.
        """
        day = _the_calendars_first_day(seed_user)
        # RE-EXPRESSED at plan step pay_calendar:C18-a under CLAUDE.md rule 5,
        # developer-confirmed 2026-09-22 ("Yes: open books before rows"; this
        # module's option: the row in the SECOND paycheck).  The books open ON
        # the calendar's first day -- this module's subject -- and since ruling
        # R-PC85 a recurring row dated on that day is inside them and never
        # generated, so the row the lines match against is filed a paycheck on.
        a_transaction(
            seed_user, name="Duke Energy", amount="180.00",
            period=a_later_period(seed_user),
        )
        line = a_bank_line(seed_user, an_import(seed_user), posted_on=day)

        review = review_set(a_scope(seed_user))

        assert review.proposals == EMPTY_TUPLE
        assert line.id not in {other.line_id for other in review.unmatched}

    def test_the_same_line_past_earlier_books_is_proposed_against_that_row(self, seed_user):
        """POSITIVE CONTROL for the case above (C18-a adversarial review, L3).

        That case's row is filed a paycheck on, so its line sits at the very
        edge of the proposer's day window; ``proposals == ()`` would pass
        there for a window that merely shrank.  The same row, the same figure
        and the line on the SAME day -- the same distance from the row -- with
        only the books moved a day earlier, so the line falls past them: it
        IS proposed, so the empty answer above is the books' and not the
        window's.  (Round 2's L-f: this control used to move the LINE a day
        later instead, one day nearer the row, so a window shrunk by one day
        would have emptied the case above and still passed here.)
        """
        day = seed_user["bootstrap_period"].start_date
        _books_open_on(seed_user, day - timedelta(days=1))
        a_transaction(
            seed_user, name="Duke Energy", amount="180.00",
            period=a_later_period(seed_user),
        )
        line = a_bank_line(seed_user, an_import(seed_user), posted_on=day)

        review = review_set(a_scope(seed_user))

        assert [proposal.line.line_id for proposal in review.proposals] == [line.id]

    def test_a_line_the_day_after_is_offered(self, seed_user):
        """The other side of the boundary, so the split is not simply "all".

        Separated from the case above deliberately: a ``>=`` written for a
        ``>`` passes every case that only ever probes one side.
        """
        day = _the_calendars_first_day(seed_user)
        line = a_bank_line(
            seed_user, an_import(seed_user),
            posted_on=day + timedelta(days=1),
        )

        review = review_set(a_scope(seed_user))

        assert [item.line.line_id for item in review.creatable] == [line.id]
        assert review.bounds.books is None

    def test_the_bound_grades_the_posting_day_and_not_the_swipe_day(self, seed_user):
        """FIRING CONTROL for a RULED behaviour nothing else exercises.

        ``cash_ledger.reject_line_before_books_open`` rules it explicitly --
        "the posting day and never the transaction day" -- and the reason is
        money rather than bookkeeping: a card swiped BEFORE the books opened
        and TAKEN after is money that left the account after the opening, so
        it is recordable, and the purchase's ``purchased_on`` is a budget
        clock rather than a movement.

        This case grades the OFFER SPLIT
        (``_gaps._split_at_books_open``); the DOOR is graded by
        ``test_the_create_door_accepts_a_swipe_made_before_the_books`` in
        ``test_the_doors.py``.
        Both are needed: an earlier draft of this case claimed to guard the
        door while asserting only on ``review_set``, so the door mutation it
        named would have survived it.  Found by adversarial test review
        2026-08-31, twice -- once for the missing coverage and once for the
        docstring that overstated what this half reached.
        """
        day = _the_calendars_first_day(seed_user)
        line = a_bank_line(
            seed_user, an_import(seed_user),
            posted_on=day + timedelta(days=1),
            transaction_on=day - timedelta(days=3),
        )

        review = review_set(a_scope(seed_user))

        assert [item.line.line_id for item in review.creatable] == [line.id]
        assert review.bounds.books is None


class TestWhatTheScreenSaysInstead:
    """The bound: a count, its day, and the figure it is inside; and what the page says of it."""

    def test_the_bound_names_the_opening_and_the_lines(self, seed_user):
        """A count with no day and no figure cannot be acted on.

        Built on ACCOUNT 10's shape -- books opening ten days into the pay
        calendar -- so the bound spans more than one day: two lines on the
        books day and one four days earlier, one line the day after.
        ``count`` is therefore not the number of days, and ``last_day`` is
        not the only day the lines fall on.

        **``last_day`` EQUALS ``opened_on`` here, and that is the fixture's
        shape rather than a property of the field.**  This docstring claimed
        the opposite -- "``opened_on`` is not ``last_day`` by accident" --
        while every held line in it falls on or before the books day, so
        ``last_day`` could have been ``opened_on`` and every assertion in the
        class would still have passed.  Found by adversarial test review
        2026-08-31; the case below separates them.
        """
        account, opened_on = _an_account_opening_inside_the_calendar(
            seed_user, days_in=10,
        )
        statement = an_import(seed_user, account=account)
        a_bank_line(
            seed_user, statement, posted_on=opened_on - timedelta(days=4),
            sequence_in_group=0,
        )
        a_bank_line(
            seed_user, statement, posted_on=opened_on, sequence_in_group=1,
        )
        a_bank_line(
            seed_user, statement, amount="-12.00", posted_on=opened_on,
            sequence_in_group=2,
        )
        a_bank_line(
            seed_user, statement, amount="-9.00",
            posted_on=opened_on + timedelta(days=1), sequence_in_group=3,
        )

        review = review_set(a_scope(seed_user, account=account))
        bound = review.bounds.books

        assert bound.count == 3
        assert bound.last_day == opened_on
        assert bound.opened_on == opened_on
        assert bound.opening_equity == Decimal("1000.00")
        # The fourth line is a day past the opening, so it is still work --
        # which is what keeps the bound a bound rather than the whole import.
        assert review.bounds.before_calendar_count == 0
        assert len(review.unmatched) == 1

    def test_a_cards_opening_is_written_as_every_page_writes_a_negative(self, seed_user):
        """A Visa opened owing $250.00, one line that day: the minus before the dollar sign.

        The statement screen keeps a card's minus sign (ruling#7059).  It read
        "$-250.00", which no page writes.
        """
        opened_on = _the_calendars_first_day(seed_user) + timedelta(days=10)
        card = create_account_via_service(
            seed_user, db.session, "Credit Card", "Visa", Decimal("-250.00"), opened_on,
        )
        a_bank_line(seed_user, an_import(seed_user, account=card), posted_on=opened_on)

        (fact,) = reconcile_page(a_scope(seed_user, account=card), None).facts

        assert "what this account started with, -$250.00 on" in fact.text

    def test_the_last_day_is_the_latest_held_line_and_not_the_books_day(self, seed_user):
        """FIRING CONTROL: ``last_day`` is ``max(held)``, not ``opened_on``.

        Every other case in this file puts a held line ON the books day, so
        the two fields coincide and neither ``max``-over-the-lines nor a plain
        ``opening.opened_on`` could be told apart -- ``said`` prints both
        dates, so even the string assertions were blind to a swap.  Here the
        books open two days after the latest line the bound holds, so the two
        differ and only the correct derivation passes.
        """
        account, opened_on = _an_account_opening_inside_the_calendar(
            seed_user, days_in=10,
        )
        statement = an_import(seed_user, account=account)
        a_bank_line(
            seed_user, statement, posted_on=opened_on - timedelta(days=4),
            sequence_in_group=0,
        )
        a_bank_line(
            seed_user, statement, amount="-12.00",
            posted_on=opened_on - timedelta(days=2), sequence_in_group=1,
        )

        bound = review_set(a_scope(seed_user, account=account)).bounds.books

        assert bound.count == 2
        assert bound.last_day == opened_on - timedelta(days=2)
        assert bound.last_day < bound.opened_on
        assert bound.opened_on == opened_on

    def test_the_two_day_bounds_are_disjoint(self, seed_user):
        """A line before BOTH bounds is counted ONCE, under the calendar.

        FIRING CONTROL for the ORDER in ``bounded_lines``.  On the developer's
        own Checking the two overlap almost completely -- 130 lines before the
        calendar and 134 on or before the books -- so applying each to the
        whole set would report 264 held back out of 378 and tell him 134 lines
        are inside an opening balance that accounts for 4.
        """
        day = _the_calendars_first_day(seed_user)
        statement = an_import(seed_user)
        a_bank_line(
            seed_user, statement, posted_on=day - timedelta(days=10),
            sequence_in_group=0,
        )
        a_bank_line(seed_user, statement, posted_on=day, sequence_in_group=1)

        bounds = review_set(a_scope(seed_user)).bounds

        assert bounds.before_calendar_count == 1
        assert bounds.books.count == 1

    def test_the_reconcile_page_says_it_once_with_where_to_change_it(self, seed_user):
        """The page says the bound in one sentence, and that one alone links to the opening.

        A line from before the calendar stands beside it, so the page says two things and the
        link is on the right one: a bound with no way to act on it is no use, and the pay
        calendar's is not changed where the opening is.
        """
        day = _the_calendars_first_day(seed_user)
        statement = an_import(seed_user)
        a_bank_line(seed_user, statement, posted_on=day, sequence_in_group=0)
        a_bank_line(
            seed_user, statement, posted_on=day - timedelta(days=10),
            sequence_in_group=1,
        )

        before, opening = reconcile_page(a_scope(seed_user), None).facts

        assert not before.is_the_opening
        assert "before your first paycheck" in before.text
        assert opening.is_the_opening
        assert opening.text.startswith(
            f"1 bank line up to {day.strftime('%b %-d, %Y')} is already counted",
        )


class TestTheGridBadgeAgreesWithTheScreen:
    """A figure and its caption may not disagree."""

    def test_a_line_the_books_cannot_hold_is_not_counted(self, seed_user):
        """FIRING CONTROL: the badge would promise work no screen offers.

        ``awaiting_review_count`` applies exactly the predicates the review
        splits on and no others; a third predicate added to one and not the
        other is how a badge comes to sit permanently non-zero.
        """
        day = _the_calendars_first_day(seed_user)
        a_bank_line(seed_user, an_import(seed_user), posted_on=day)

        assert awaiting_review_count(
            seed_user["account"].id, BalanceContext.build(seed_user["user"].id),
        ) == 0

    def test_it_still_equals_proposals_plus_unmatched(self, seed_user):
        """The invariant the badge exists to keep, with BOTH kinds present.

        **The fixture stages a row for the later line to be PROPOSED against,
        and the proposal set is asserted non-empty.**  A first version staged
        two bank lines and nothing else, so ``review.proposals`` was empty and
        the equality reduced to ``1 == 0 + 1`` -- a claim about a sum with one
        term, over a docstring saying both kinds were present.  Measured by
        adversarial test-quality review 2026-08-31.

        **The lines are counted through the PROPOSALS' own line tuples**, not
        by ``len(proposals)``: one proposal can name several lines, so the
        count of proposals is not the count of lines the badge is comparing
        against.  ``test_awaiting_count.py``'s sibling invariant already
        spells it this way.
        """
        day = _the_calendars_first_day(seed_user)
        statement = an_import(seed_user)
        a_bank_line(seed_user, statement, posted_on=day, sequence_in_group=0)
        a_bank_line(
            seed_user, statement, posted_on=day + timedelta(days=1),
            sequence_in_group=1,
        )
        # RE-EXPRESSED at plan step pay_calendar:C18-a under CLAUDE.md rule 5,
        # developer-confirmed 2026-09-22 ("Yes: open books before rows"; this
        # module's option: the row in the SECOND paycheck).  The books open ON
        # the calendar's first day -- this module's subject -- and since ruling
        # R-PC85 a recurring row dated on that day is inside them and never
        # generated, so the row the lines match against is filed a paycheck on.
        a_transaction(
            seed_user, name="Duke Energy", amount="180.00",
            period=a_later_period(seed_user),
        )
        db.session.flush()

        review = review_set(a_scope(seed_user))
        counted = awaiting_review_count(
            seed_user["account"].id, BalanceContext.build(seed_user["user"].id),
        )
        proposed_lines = {proposal.line.line_id for proposal in review.proposals}

        assert review.proposals, (
            "this case is about proposals PLUS unmatched; with none staged "
            "the equality below has only one term"
        )
        # ``unmatched`` holds the PARKED lines too since plan step
        # ``bank_import:X-gm``, so this union is the inbox only where none is
        # parked -- which this fixture stages.  Adding one here would fail
        # loudly rather than pass for the wrong reason.
        assert counted == len(proposed_lines) + len(review.unmatched)
        assert counted == 1
