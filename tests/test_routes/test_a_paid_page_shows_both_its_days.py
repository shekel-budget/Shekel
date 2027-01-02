"""A paid item's window shows the day it was paid and the day its bank took it (step#6537).

Matched to a bank line, a payment has two days: the day he paid it, which is his to put right, and
the day it posted, which is the line's and locked while it is matched (the Decision on step#6537,
ruling#7314).  With no line there is one day and one box, as before.  What a correction does to
what is stored is ``test_the_day_it_was_paid``'s; here each press posts what the window draws.

**The examples**: Water, $40.00 from Checking, or a $40.00 refund into it, marked Paid on day 3;
and $500.00 from Checking to Savings, marked Paid the same day.  Days are counted from the seeded
paycheck's first day.
"""

import re
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transaction import Transaction
from tests._events import (
    BankDay,
    HowKnown,
    event_of,
    matched,
    matches,
    paid,
    side_on,
    transferred,
    unmatched,
)
from tests._form_controls import BrowserHoldsThePress, press
from tests._plans import a_line, a_plan, day_of, savings_of
from tests._popup_presses import committed, refused
from tests._test_helpers import create_account_via_service, create_transfer
from tests.test_routes._paid_items import page_of, paid_on_box
from tests.test_routes._undo_button import sentence

_FORTY = Decimal("40.00")
_FIVE_HUNDRED = Decimal("500.00")


def _says(seed_user, after):
    """Day *after* as the window words it: "Jan 3"."""
    day = day_of(seed_user, after)
    return f"{day:%b} {day.day}"


def _posts(seed_user, after):
    """Day *after* as a date box holds it."""
    return day_of(seed_user, after).isoformat()


def _what_happened(page):
    """The window's one line on what became of the item."""
    [said] = re.findall(r'<div class="item-window__said[^"]*">(.*?)</div>', page, re.S)
    return sentence(said)


def _days(page):
    """Each date box the window draws: ``{its label: (what it holds, whether it is locked)}``."""
    drawn = {}
    for box_id, label in re.findall(r'<label for="([^"]*)">([^<]*)</label>', page):
        tag = re.search(rf'<input type="date"[^>]*id="{re.escape(box_id)}"[^>]*>', page, re.S)
        if tag is not None:
            drawn[label.strip()] = (
                re.search(r'value="([^"]*)"', tag.group()).group(1), "bank-locked" in tag.group(),
            )
    return drawn


def _shown(item, line):
    """Match *item* to its bank line."""
    matched(line, item)
    db.session.commit()


@pytest.fixture(name="water", params=[False, True], ids=["bill", "deposit"])
def _water(request, seed_user):
    """Water, out of Checking or into it, marked Paid on day 3."""
    water = a_plan(seed_user, "Water", _FORTY, is_income=request.param)
    paid(water, on=day_of(seed_user, 3))
    db.session.commit()
    return water


@pytest.fixture(name="transfer")
def _transfer(seed_user):
    """$500.00 from Checking to Savings, marked Paid on day 3."""
    transfer = create_transfer(
        seed_user, seed_user["account"], savings_of(seed_user), seed_user["bootstrap_period"],
        _FIVE_HUNDRED,
    )
    db.session.commit()
    transferred(transfer, on=day_of(seed_user, 3))
    db.session.commit()
    return transfer


def _verb(water):
    """What its window calls what became of it."""
    return "Received" if water.is_income else "Paid"


def _waters_amount(water):
    """What its line says, signed."""
    return _FORTY if water.is_income else -_FORTY


class TestABillOrADeposit:
    """Water."""

    def test_unmatched_it_has_one_day(self, auth_client, seed_user, water):
        """The one box, his to change."""
        page = page_of(auth_client, water)

        assert _what_happened(page) == f"{_verb(water)} {_says(seed_user, 3)}"
        assert _days(page) == {f"{_verb(water)} on": (_posts(seed_user, 3), False)}

    @pytest.mark.parametrize("days", [(3, 5, 4), (1, 3, 1)], ids=[
        "the bank took it later", "the bank says it was spent before he marked it",
    ])
    def test_matched_it_has_both(self, auth_client, seed_user, water, days):
        """The day it was paid is his to put right, and the day it posted is the line's."""
        was_paid, posted, spent = days
        _shown(water, a_line(seed_user, _waters_amount(water), posted=posted, spent=spent))

        page = page_of(auth_client, water)

        assert _what_happened(page) == (
            f"{_verb(water)} {_says(seed_user, was_paid)}, posted {_says(seed_user, posted)}, "
            "matched to your bank"
        )
        assert _days(page) == {
            f"{_verb(water)} on": (_posts(seed_user, was_paid), False),
            "Posted": (_posts(seed_user, posted), True),
        }

    def test_taken_the_day_it_was_paid_one_day_is_said(self, auth_client, seed_user, water):
        """And both boxes are there, since either may be found wrong."""
        _shown(water, a_line(seed_user, _waters_amount(water), posted=3))

        page = page_of(auth_client, water)

        assert _what_happened(page) == (
            f"{_verb(water)} {_says(seed_user, 3)}, matched to your bank"
        )
        assert list(_days(page)) == [f"{_verb(water)} on", "Posted"]


class TestATransfer:
    """$500.00 from Checking to Savings."""

    @staticmethod
    def _shown_by(seed_user, transfer, *, checking=None, savings=None):
        """Match the lines there are, each ``(the day it posted, the day it says)``."""
        for account, amount, line in (
            (transfer.from_account, -_FIVE_HUNDRED, checking),
            (transfer.to_account, _FIVE_HUNDRED, savings),
        ):
            if line is not None:
                posted, spent = line
                _shown(transfer, a_line(
                    seed_user, amount, posted=posted, spent=spent, account=account,
                ))

    @pytest.mark.parametrize("lines, said", [
        ({}, "Paid {3}"),
        ({"checking": (3, None)}, "Paid {3}, matched to your bank"),
        (
            {"checking": (5, 4)},
            "Paid {3}, left Checking {5}, reached Savings {5}, matched to your bank",
        ),
        (
            {"savings": (5, 4)},
            "Paid {3}, left Checking {5}, reached Savings {5}, matched to your bank",
        ),
        (
            {"checking": (3, 1)},
            "Paid {1}, left Checking {3}, reached Savings {3}, matched to your bank",
        ),
        (
            {"checking": (3, None), "savings": (5, None)},
            "Left Checking {3}, reached Savings {5}, matched to your bank",
        ),
    ], ids=[
        "no line", "checking took it that day", "checking took it later",
        "savings got it later", "checking spent it before he marked it",
        "savings got it after checking let it go",
    ])
    def test_it_says_each_day_that_is_another(
        self, auth_client, seed_user, transfer, lines, said,
    ):
        """The day it was paid is said apart where it is not the day it left."""
        self._shown_by(seed_user, transfer, **lines)

        assert _what_happened(page_of(auth_client, transfer)) == re.sub(
            r"\{(\d)\}", lambda day: _says(seed_user, int(day.group(1))), said,
        )

    @pytest.mark.parametrize("lines, drawn", [
        ({}, ["Left Checking on", "Reached Savings on"]),
        ({"savings": (5, None)}, ["Left Checking on", "Reached Savings on"]),
        ({"checking": (5, 4)}, ["Paid on", "Left Checking on", "Reached Savings on"]),
    ], ids=["no line", "savings'", "checking's"])
    def test_the_day_paid_has_a_box_where_checking_has_the_banks(
        self, auth_client, seed_user, transfer, lines, drawn,
    ):
        """Until then the day typed for Checking is his word for both."""
        self._shown_by(seed_user, transfer, **lines)

        days = _days(page_of(auth_client, transfer))

        assert list(days) == drawn
        if "Paid on" in days:
            assert days["Paid on"] == (_posts(seed_user, 3), False)
            assert days["Left Checking on"] == (_posts(seed_user, 5), True)


@pytest.fixture(name="item", params=["bill", "transfer"])
def _item(request, seed_user):
    """Water or the transfer, marked Paid on day 3; Checking took it on day 5, spent day 4."""
    if request.param == "transfer":
        item, amount = request.getfixturevalue("transfer"), -_FIVE_HUNDRED
    else:
        item, amount = a_plan(seed_user, "Water", _FORTY), -_FORTY
        paid(item, on=day_of(seed_user, 3))
        db.session.commit()
    _shown(item, a_line(seed_user, amount, posted=5, spent=4))
    return item


def _in_checking(item):
    """The side of *item* on Checking."""
    return side_on(event_of(item), item.account_id if isinstance(item, Transaction)
                   else item.from_account_id)


def _save(client, item, day, **typed):
    """Save pressed in *item*'s window, with *day* typed as the day it was paid; not sent yet."""
    page = page_of(client, item)
    return press(page, "Save", **{paid_on_box(page): day}, **typed)


class TestPuttingItRight:
    """The box typed over, and Save pressed."""

    def test_the_day_typed_is_the_day_it_was_paid(self, auth_client, seed_user, item):
        """The line's own day and amount stand, and so does the match."""
        before = matches()

        answer = _save(auth_client, item, _posts(seed_user, 1)).send(auth_client)

        assert answer.status_code == 200
        committed()
        assert event_of(item).happened_on == day_of(seed_user, 1)
        assert _in_checking(item).bank_day == BankDay(day_of(seed_user, 5), HowKnown.BANK)
        assert matches() == before
        assert _days(page_of(auth_client, item))["Paid on"] == (_posts(seed_user, 1), False)

    def test_left_alone_it_says_nothing(self, auth_client, item):
        """A note is saved, and nothing of the payment."""
        before = event_of(item)

        answer = press(page_of(auth_client, item), "Save", notes="by phone").send(auth_client)

        assert answer.status_code == 200
        committed()
        assert db.session.get(type(item), item.id).notes == "by phone"
        assert event_of(item) == before

    def test_emptied_it_says_nothing(self, auth_client, item):
        """A payment always has a day, so an empty box takes none away."""
        before = event_of(item)

        answer = _save(auth_client, item, "").send(auth_client)

        assert answer.status_code == 200
        committed()
        assert event_of(item) == before

    def test_a_day_after_the_bank_says_it_was_spent_is_held_by_the_box(
        self, auth_client, seed_user, item,
    ):
        """The browser says so before anything is sent, day 5 being the one it posted."""
        with pytest.raises(BrowserHoldsThePress):
            _save(auth_client, item, _posts(seed_user, 5))

    def test_and_by_the_save_where_the_page_was_older(self, auth_client, seed_user, item):
        """In words, and what was typed beside it is not saved either."""
        before = event_of(item)
        page = page_of(auth_client, item)
        sent = press(page, "Save", notes="by phone")
        sent.posted[paid_on_box(page)] = [_posts(seed_user, 5)]

        refused(
            sent.send(auth_client),
            f"Nothing was saved. The bank says this was paid on {_says(seed_user, 4)}, "
            f"{day_of(seed_user, 4).year}, so it can't have been paid later than that.",
        )

        assert event_of(item) == before
        assert db.session.get(type(item), item.id).notes is None

    def test_with_the_match_undone_in_another_tab(self, auth_client, seed_user, item):
        """The page is out of date: nothing is saved, and it says so."""
        pressed = _save(auth_client, item, _posts(seed_user, 1))
        [match] = matches()
        unmatched(match)
        db.session.commit()
        before = event_of(item)

        refused(pressed.send(auth_client), "The bank match this page showed has been undone.")

        assert event_of(item) == before


def test_credit_beside_a_changed_due_date_keeps_neither_as_his(auth_client, seed_user):
    """Pharmacy, $55.00 due on day 2, its date typed as day 4 as it is put on the card.

    The card takes it from the day the window named, which was day 2, and he said no day.
    """
    create_account_via_service(
        seed_user, db.session, "Credit Card", "Visa", Decimal("0.00"), day_of(seed_user),
    )
    pharmacy = a_plan(
        seed_user, "Pharmacy", Decimal("55.00"), due_date=day_of(seed_user, 2),
    )
    db.session.commit()

    answer = press(
        page_of(auth_client, pharmacy), "Put on credit card", due_date=_posts(seed_user, 4),
    ).send(auth_client)

    assert answer.status_code == 200
    committed()
    assert pharmacy.due_date == day_of(seed_user, 4)
    assert event_of(pharmacy).side.bank_day == BankDay(
        day_of(seed_user, 2), HowKnown.FILLED_IN,
    )
