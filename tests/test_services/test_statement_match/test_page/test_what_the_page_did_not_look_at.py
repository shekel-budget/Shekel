"""The facts in the page's "What is this page?" box: each is there only while it is true."""

from datetime import date
from decimal import Decimal

from app.services.liability_sign import WordedBalance
from app.services.statement_match import BooksBound, ReviewBounds
from app.services.statement_match._compared import Comparison
from app.services.statement_match._facts import facts
from tests._empty import EMPTY_TUPLE

DEC_23 = date(2026, 12, 23)


def _bounds(**what):
    """What a review left out: nothing, but for *what*."""
    return ReviewBounds(**{
        "calendar_opens": date(2026, 3, 26), "before_calendar_count": 0,
        "before_calendar_last_day": None, "crowded_days": (), "unpriceable_count": 0,
        "unpriceable_elsewhere_count": 0, "books": None,
    } | what)


def _compared(**more):
    """The bank and Shekel agreeing on Dec 23."""
    held = WordedBalance(figure=Decimal("100.00"), word=None)
    return Comparison(**{
        "day": DEC_23, "bank": held, "shekel": held, "apart": Decimal("0.00"),
        "not_posted": Decimal("0.00"), "later_days": 0, "records_through": None,
    } | more)


def _said(bounds, compared=None):
    """The sentences alone."""
    return [fact.text for fact in facts(bounds, compared)]


def test_a_page_that_looked_at_everything_says_nothing():
    """No sentence for a thing that is not so."""
    assert facts(_bounds(), _compared()) == EMPTY_TUPLE


def test_the_days_no_statement_has_reached():
    """The last day compared, and how far his records run."""
    assert _said(_bounds(), _compared(later_days=2, records_through=date(2026, 12, 25))) == [
        "Your bank and Shekel are compared through Dec 23, 2026, the last day a statement "
        "gives a balance for. Your records run through Dec 25, 2026.",
    ]


def test_lines_from_before_his_first_paycheck():
    """One line and several each read as a sentence does."""
    last = date(2026, 3, 25)

    assert _said(_bounds(before_calendar_count=1, before_calendar_last_day=last)) == [
        "1 bank line up to Mar 25, 2026 is from before your first paycheck in Shekel, so "
        "nothing here could be it.",
    ]
    assert _said(_bounds(before_calendar_count=130, before_calendar_last_day=last)) == [
        "130 bank lines up to Mar 25, 2026 are from before your first paycheck in Shekel, so "
        "nothing here could be one of them.",
    ]


def test_lines_the_account_started_with():
    """The one fact with somewhere to go: where the first balance is changed."""
    bound = BooksBound(
        opened_on=date(2026, 3, 26), opening_equity=Decimal("1204.10"), count=4,
        last_day=date(2026, 3, 26),
    )

    (fact,) = facts(_bounds(books=bound), None)

    assert fact.is_the_opening
    assert fact.text == (
        "4 bank lines up to Mar 26, 2026 are already counted in what this account started "
        "with, $1,204.10 on Mar 26, 2026."
    )


def test_a_day_with_too_many_items():
    """Each day, named."""
    assert _said(_bounds(crowded_days=(date(2026, 12, 3), date(2026, 12, 5)))) == [
        "Too many of your items fall on Dec 3, 2026 and Dec 5, 2026 for Shekel to look for "
        "several that add up to one bank line.",
    ]


def test_items_with_no_amount():
    """Here, and on his other accounts."""
    assert _said(_bounds(unpriceable_count=1, unpriceable_elsewhere_count=3)) == [
        "Shekel can't work out the amount of 1 of your items, so it suggested it for no line.",
        "Shekel can't work out the amount of 3 of the items on your other accounts, so it "
        "couldn't check whether a line here is one of them.",
    ]
