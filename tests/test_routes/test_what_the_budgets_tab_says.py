"""The words, the figures and the chart of each line of Analytics' Budgets (step#7650).

Each line is made by hand (:func:`tests._budgets.a_line`): its rounds are two weeks apart from
January 8, 2026, and it comes round 26 times a year, as its owner's paychecks do, where it says
no other.  What a line comes to is ``test_budget_check.py``'s; what is read here is how it is
said, and the tab itself is ``test_analytics/test_the_budgets_tab.py``'s.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.models.transfer_template import TransferTemplate
from app.routes._budgets_view import budgets_shown, line_on_recurring
from app.services.budget_check import BudgetCheck, BudgetKind, Cancelled, SameName, Skips
from app.services.budget_rounds import RoundState
from tests._budgets import a_line
from tests._empty import EMPTY_TUPLE

_BILL, _ONE_TIME, _KEEPS = BudgetKind.BILL, BudgetKind.ONE_TIME, BudgetKind.TOPPED_UP
_CANCELLED, _UNUSED = RoundState.CANCELLED, RoundState.UNUSED
_SET = date(2025, 12, 1)


def _shown(*off, cancelled=(), rest=(), through=date(2026, 3, 12)):
    """The tab of these lines."""
    return budgets_shown(
        BudgetCheck(off, tuple(cancelled), tuple(rest), through), Decimal("26"),
    )


def _line(*asked, **said):
    """A budget to look at, as it is drawn."""
    [line] = _shown(a_line(*asked, **said)).off
    return line


def _rest(*asked, **said):
    """A budget with nothing to look at, as it is drawn."""
    [line] = _shown(rest=[a_line(*asked, **said)]).rest
    return line


def _skipped(*in_a_row, in_the_year=0, has_come=True):
    """The rounds nothing came of."""
    return Skips(in_the_year, in_a_row, has_come)


class TestWhatItComesTo:
    """The figure, what it is of, and the amount beside it."""

    def test_the_average_of_a_paycheck(self):
        """(150 + 130) / 2 = $140.00 a paycheck where $100.00 is planned."""
        line = _line("100.00", "150.00", "130.00")

        assert (line.figure, line.unit) == (Decimal("140.00"), "a paycheck")
        assert (line.planned_word, line.planned) == ("planned", Decimal("100.00"))
        assert (line.caption, line.starts_on) == ("every paycheck", date(2027, 1, 7))

    @pytest.mark.parametrize(("a_year", "came", "said", "unit"), [
        ("12", ["90.00", "96.00"], {}, "a month"),
        ("12", ["90.00"], {}, "a month"),
        ("1", ["90.00"], {}, "last time, Jan 8, 2026"),
        ("4", ["90.00", "96.00"], {}, "on average"),
        ("1", ["90.00"], {"kind": _BILL, "price": "90.00"}, "each time"),
        ("4", ["90.00", "90.00"], {"kind": _BILL, "price": "90.00"}, "each time"),
    ])
    def test_what_the_figure_is_of(self, a_year, came, said, unit):
        """"A month" where it comes monthly, else which time it was, or what the figure is."""
        assert _line("50.00", *came, a_year=a_year, **said).unit == unit

    def test_a_paycheck_is_his_own(self):
        """Paid weekly, 52 a year is every paycheck and 26 is not."""
        lines = [a_line("50.00", "90.00", "96.00", a_year=times) for times in ("52", "26")]

        shown = budgets_shown(BudgetCheck(tuple(lines), (), (), None), Decimal("52"))

        assert [line.unit for line in shown.off] == ["a paycheck", "on average"]

    def test_the_money_set_aside_is_no_fault(self):
        """Past the amount, it is said without a side, which would colour it."""
        line = _line("50.00", "80.00", "30.00", "70.00", kind=_ONE_TIME)

        assert (line.caption, line.planned_word) == ("one-time expenses", "set aside")
        assert (line.side, line.counts) == (None, "more than that in 2 of 3")
        assert line.is_one_time is True
        less = _line("50.00", "20.00", "30.00", kind=_ONE_TIME)
        assert less.counts == "less than that in 2 of 2"


class TestHowOften:
    """How many times were past the amount, or by how much the one was."""

    @pytest.mark.parametrize(("came", "side", "counts"), [
        (["150.00", "90.00", "130.00"], "over", "over in 2 of 3"),
        (["50.00", "120.00", "60.00"], "under", "under in 2 of 3"),
        (["107.00"], "over", "$7.00 over"),
        (["92.50"], "under", "$7.50 under"),
    ])
    def test_over_or_under(self, came, side, counts):
        """Of several, how many; of one, by how much."""
        line = _line("100.00", *came)

        assert (line.side, line.counts) == (side, counts)

    def test_the_times_nothing_came_of_it(self):
        """They are in no average, so they are said beside the count."""
        line = _line("100.00", "150.00", "130.00", skips=_skipped(in_the_year=3))

        assert line.counts == "over in 2 of 2, 3 skipped"

    @pytest.mark.parametrize(("came", "said", "counts"), [
        (["100.00"] * 3, {}, "as planned every time"),
        (["100.00"], {}, "as planned last time, Jan 8, 2026"),
        (["80.00", "120.00"], {}, "as planned on average"),
        (["80.00", "100.00", "100.00"], {"kind": _BILL, "price": "100.00"},
         "as planned the last 2 times"),
        (["100.00"] * 3, {"kind": _BILL, "price": "100.00"}, "as planned every time"),
    ])
    def test_as_planned(self, came, said, counts):
        """$100.00 planned and $100.00 come to, by every time, the average or the price."""
        line = _rest("100.00", *came, **said)

        assert (line.counts, line.figure) == (counts, Decimal("100.00"))


def test_the_only_time_counted_says_which_it_was():
    """Beside the figure on top, and with the count where it is folded away, once either way."""
    skips = _skipped(in_the_year=1)
    top = _line("100.00", "107.00", a_year="1", skips=skips)
    folded = _rest("100.00", "103.00", a_year="1", skips=skips)

    assert (top.unit, top.counts) == ("last time, Jan 8, 2026", "$7.00 over, 1 skipped")
    assert folded.counts == "$3.00 over last time, Jan 8, 2026, 1 skipped"


@pytest.mark.parametrize(("said", "why"), [
    ({"skips": _skipped(_CANCELLED)}, "Cancelled last time"),
    ({"skips": _skipped(_UNUSED, has_come=False)}, "Nothing bought last time"),
    ({"kind": _BILL, "set_on": _SET}, "Not paid since you changed it"),
    ({"kind": _KEEPS, "set_on": _SET}, "Nothing counted since you changed it"),
    ({"skips": _skipped(has_come=False)}, "Nothing bought yet"),
    ({"skips": _skipped(has_come=False), "set_on": _SET}, "Nothing bought yet"),
    ({"kind": _BILL, "skips": _skipped(has_come=False)}, "Not paid yet"),
    ({"kind": _BILL, "skips": _skipped(has_come=False), "set_on": _SET}, "Not paid yet"),
    ({"kind": _BILL}, "Too soon to say"),
    ({}, "Too soon to say"),
    ({"kind": _ONE_TIME, "set_on": _SET}, "Too soon to say"),
])
def test_why_nothing_counts(said, why):
    """Bought things count once their paycheck is finished, a bill once it is paid."""
    line = _rest("100.00", **said)

    assert (line.counts, line.figure, line.planned) == (why, None, Decimal("100.00"))


class TestNotes:
    """What else explains a line."""

    def test_one_time_alone_did_it(self):
        """400 among hundreds: the other three average 100.00, as planned."""
        line = _line("100.00", "100.00", "400.00", "100.00", "100.00")

        assert line.notes == ("One time did it: $400.00 on Jan 22",)

    def test_a_bills_new_price(self):
        """Charged 90.00 twice on 80.00."""
        line = _line("80.00", "80.00", "90.00", "90.00", kind=_BILL, price="90.00")

        assert line.notes == ("Charged $90.00 the last 2 times",)
        assert line.counts == "over in 2 of 3"

    @pytest.mark.parametrize(("items", "note"), [
        (1, "$12.50 more on 1 one-time item of the same name"),
        (2, "$12.50 more on 2 one-time items of the same name"),
    ])
    def test_one_time_items_of_its_name(self, items, note):
        """On top or folded away, since no record says which time they belong to."""
        same_name = SameName(items, Decimal("12.50"))

        assert _line("100.00", "150.00", same_name=same_name).notes == (note,)
        assert _rest("100.00", "101.00", same_name=same_name).notes == (note,)

    def test_money_topped_up_that_came_to_less_shows_no_figure(self):
        """$80.00 of $100.00: saving some is what it is for.

        Running over it shows one, and so does a bill of $98.00.
        """
        under = _rest("100.00", "80.00", "80.00", kind=_KEEPS)
        over = _rest("100.00", "102.00", "102.00", kind=_KEEPS)
        bill = _rest("100.00", "98.00", "98.00", kind=_BILL)

        assert (under.figure, under.counts) == (None, "under in 2 of 2")
        assert (over.figure, over.counts) == (Decimal("102.00"), "over in 2 of 2")
        assert (bill.figure, bill.counts) == (Decimal("98.00"), "under in 2 of 2")


class TestTheChart:
    """A bar a round, up from the line of the amount planned or down from it."""

    def test_each_round_by_how_far_off_it_was(self):
        """150 is the furthest, 20 up; 90 is a fifth of that, 4 down; 100 is a sliver.

        The line is 22 down.  Bars are 14 wide in strips of 16, which is the most a strip is.
        """
        chart = _line("100.00", "150.00", "90.00", "100.00").chart

        assert [each[:5] for each in chart.bars] == [
            (0, 1, 2, 20, True), (16, 17, 22, 4, False), (32, 33, 22, 1.5, False),
        ]
        assert [each.says for each in chart.bars] == [
            "Jan 8: $150.00", "Jan 22: $90.00", "Feb 5: $100.00",
        ]
        assert (chart.step, chart.bar_wide, chart.middle, chart.reach) == (16, 14, 22, 48)
        assert chart.says == (
            "Food, each time beside $100.00: Jan 8: $150.00, Jan 22: $90.00, Feb 5: $100.00"
        )

    def test_many_share_the_width(self):
        """Forty-six in 184 are 4 apart, each bar 2; the last ends the line at 184."""
        chart = _line("100.00", *["150.00"] * 46).chart

        assert (chart.step, chart.bar_wide, chart.reach) == (4, 2, 184)
        assert (chart.wide, chart.bars[-1].slot) == (184, 180)

    def test_one_round_is_no_chart(self):
        """Its figure is the whole of it."""
        assert _line("100.00", "150.00").chart is None


def test_an_amount_suggested_and_one_left():
    """A bill at 90.00 twice on 80.00; then the same, once he has said no to 90.00."""
    bill = {"kind": _BILL, "price": "90.00"}
    asked = _line("80.00", "90.00", "90.00", **bill)
    left = _line("80.00", "90.00", "90.00", said_no=("90.00", "80.00"), **bill)

    assert (asked.use, asked.was_left) == (Decimal("90.00"), False)
    assert (left.use, left.was_left) == (None, True)


class TestTheItemsCancelled:
    """What its owner keeps cancelling, an expense or a transfer."""

    @pytest.mark.parametrize(("run", "counts"), [
        ((_CANCELLED, _CANCELLED), "Cancelled the last 2 times"),
        ((_UNUSED, _CANCELLED, _CANCELLED), "Nothing bought the last 3 times"),
    ])
    def test_cancelled_only_where_he_cancelled_every_one(self, run, counts):
        """One closed with nothing bought was not cancelled."""
        item = a_line("40.00").item
        [line] = _shown(cancelled=[
            Cancelled(item, "Every 6 months", Decimal("40.00"), run, SameName(1, Decimal("9.00"))),
        ]).cancelled

        assert (line.item, line.is_transfer, line.planned) == (item, False, Decimal("40.00"))
        assert (line.caption, line.counts) == ("every 6 months", counts)
        assert line.notes == ("$9.00 more on 1 one-time item of the same name",)

    def test_a_transfer_is_one(self):
        """Its form and its archive are a transfer's."""
        [line] = _shown(cancelled=[Cancelled(
            TransferTemplate(name="To savings"), "Every paycheck", Decimal("250.00"),
            (_CANCELLED, _CANCELLED), None,
        )]).cancelled

        assert (line.is_transfer, line.notes) == (True, EMPTY_TUPLE)


class TestTheTabWhole:
    """What is said round the lines."""

    def test_what_opens_the_rest(self):
        """"The other" where there are some to look at."""
        food, two = a_line("100.00", "150.00"), [a_line("100.00", "100.00")] * 2

        assert _shown(food, rest=two).rest_says == (
            "The other 2: close to their amount, or too soon to say"
        )
        assert _shown(rest=two).rest_says == (
            "All 2: close to their amount, or too soon to say"
        )
        assert _shown(food, rest=two[:1]).rest_says == (
            "1 other: close to its amount, or too soon to say"
        )

    def test_nothing_to_look_at(self):
        """Said where there is no line to look at, and another where there is none at all."""
        food = a_line("100.00", "150.00")

        assert _shown(food).nothing_to_look_at is None
        assert _shown(cancelled=[Cancelled(
            food.item, "Yearly", Decimal("1.00"), (_CANCELLED, _CANCELLED), None,
        )]).nothing_to_look_at is None
        assert _shown(rest=[food]).nothing_to_look_at == (
            "Nothing to look at: no budget is far from what it really comes to."
        )
        assert _shown().nothing_to_look_at == (
            "Nothing here yet. Once an expense on Recurring has come round, you'll see here "
            "what it really came to."
        )

    def test_how_far_it_is_counted(self):
        """To the last finished paycheck's end, or not yet at all."""
        assert _shown().counted_through == "Mar 12"
        assert _shown(through=None).counted_through is None
        assert _shown().days_to_post == 5


def test_what_the_line_on_recurring_says():
    """An amount to use comes before the budgets to look at, which are not all of them."""
    bill = {"kind": _BILL, "price": "90.00"}
    use = a_line("80.00", "90.00", "90.00", **bill)
    look = a_line("100.00", "150.00")
    again = Cancelled(look.item, "Yearly", Decimal("1.00"), (_CANCELLED, _CANCELLED), None)

    def said(off=(), cancelled=(), rest=()):
        return line_on_recurring(BudgetCheck(off, cancelled, rest, None))

    assert said((use, look), (again,)) == "1 new amount to use"
    assert said((use, use)) == "2 new amounts to use"
    assert said((look,), (again,)) == "2 budgets to look at"
    assert said((look,)) == said((), (again,)) == "1 budget to look at"
    assert said(rest=(look,)) is None
