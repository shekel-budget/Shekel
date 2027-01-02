"""A companion closes an envelope: the question asked first, and what the answer does.

step#7082, ruling#7349 (4B): "Close this envelope" stands at the foot of an open card,
asks before it closes, and says where the money left goes.  The owner's "Close envelope",
and a bill's Mark Paid, are one press as they were (ruling#7345, 7A).  "Yes" closes only what the
question described: its form posts the figures it named, and the door compares them.

The money, worked by hand: Gas is planned at $80.00.  With $57.75 bought, $22.25 is
left, and closing it gives checking that $22.25 back.  With $80.00 bought nothing is
left, nor with $90.00.  With nothing bought the close records all $80.00 as spent, so
checking is where it was.
"""

import re
from collections.abc import Callable
from decimal import Decimal
from html import unescape
from typing import NamedTuple

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.utils.dates import display_today
from tests._another_paycheck import recorded_money_counts_one_paycheck_on
from tests._events import bought, paid, payment_of, purchases_of
from tests._grid_reads import phone_id
from tests._popups import bills_popup
from tests._unplanned import bought_once, set_aside

from ._helpers import checking_after, foot_of, gas_with, press_yes


def _question(foot):
    """What the foot asks before it closes, as it is read."""
    return " ".join(unescape(re.search(r"<p[^>]*>(.*?)</p>", foot, re.S)[1]).split())


class TestTheQuestion:
    """What is said before the press, off the figures the card shows."""

    @pytest.mark.parametrize(("spent", "asked"), [
        (("12.35", "45.40"), "Close Gas? The $22.25 left goes back to Checking."),
        (("80.00",), "Close Gas? Nothing is left in it."),
        (("90.00",), "Close Gas? Nothing is left in it."),
        ((), "Record the whole $80.00 as spent?"),
    ])
    def test_it_says_where_the_money_goes(self, companion_client, seed_user, now, spent, asked):
        """$22.25 left, none left, $10.00 over, and nothing bought at all."""
        foot = foot_of(companion_client, gas_with(seed_user, spent, period=now))

        assert _question(foot) == asked
        link = "Close this envelope" if spent else "All spent, nothing to list"
        assert link in foot[:foot.index('class="collapse"')]

    def test_it_is_folded_until_the_link_is_pressed(self, companion_client, seed_user, now):
        """The press that closes is inside the fold, and "Keep it open" folds it again."""
        row = gas_with(seed_user, ("57.75",), period=now)
        foot = foot_of(companion_client, row)
        shown, folded = foot.split('<div class="collapse" ')

        assert "submit" not in shown
        assert 'type="submit"' in folded
        target = f'data-bs-target="#card-close-tp-{row.id}"'
        assert shown.count(target) == 1
        assert re.search(rf"{re.escape(target)}[^>]*>Keep it open<", folded)


class TestTheAnswer:
    """What "Yes" does is what the question said."""

    def test_the_money_left_goes_back(self, companion_client, seed_user, now):
        """Checking ends the paycheck $22.25 higher, and the card offers the Undo."""
        row = gas_with(seed_user, ("12.35", "45.40"), period=now)
        before = checking_after(seed_user, now)

        answer = press_yes(companion_client, foot_of(companion_client, row))

        assert answer.status_code == 200
        assert checking_after(seed_user, now) == before + Decimal("22.25")
        card = answer.get_data(as_text=True)
        assert f'hx-post="/transactions/{row.id}/reopen"' in card
        assert "close-envelope" not in card

    def test_all_spent_records_the_whole_plan(self, companion_client, seed_user, now):
        """$80.00 is paid, checking is where it was, and it is theirs to undo."""
        row = gas_with(seed_user, period=now)
        before = checking_after(seed_user, now)

        answer = press_yes(companion_client, foot_of(companion_client, row))

        assert answer.status_code == 200
        assert payment_of(db.session.get(Transaction, row.id)).amount == Decimal("80.00")
        assert checking_after(seed_user, now) == before
        assert companion_client.post(f"/transactions/{row.id}/reopen", data={
            "card_prefix": "tp",
            "version_id": db.session.get(Transaction, row.id).version_id,
        }).status_code == 200
        db.session.expire_all()
        assert (
            db.session.get(Transaction, row.id).status_id
            == ref_cache.status_id(StatusEnum.PROJECTED)
        )


def _a_purchase_is_added(_owner, row):
    """The owner records $12.35 under Gas from another device."""
    bought(row, Decimal("12.35"), display_today())
    db.session.commit()


def _its_purchases_are_deleted(owner, row):
    """The owner deletes what was bought under Gas."""
    for one in purchases_of(row):
        assert owner.delete(f"/transactions/{row.id}/entries/{one.ref}").status_code == 200


def _its_plan_is_changed(owner, row):
    """The owner plans $100.00 for this Gas."""
    assert owner.patch(f"/transactions/{row.id}", data={
        "estimated_amount": "100.00", "estimated_amount_as_rendered": "80.00",
        "version_id": row.version_id,
    }).status_code == 200


class _Late(NamedTuple):
    """What was bought when the question was drawn, what changed, and the question since."""

    spent: tuple[str, ...]
    change: Callable
    asked_now: str


class TestAnAnswerThatCameTooLate:
    """The envelope changed after the question was drawn, so "Yes" is to another one."""

    @pytest.mark.parametrize("late", [
        # Asked to record $80.00; $80.00 - $12.35 = $67.65 is left now.
        _Late((), _a_purchase_is_added, "Close Gas? The $67.65 left goes back to Checking."),
        # Asked to give $22.25 back; with nothing bought it would record $80.00.
        _Late(("57.75",), _its_purchases_are_deleted, "Record the whole $80.00 as spent?"),
        # Asked to give $22.25 back; $100.00 - $57.75 = $42.25 is left now.
        _Late(
            ("57.75",), _its_plan_is_changed,
            "Close Gas? The $42.25 left goes back to Checking.",
        ),
    ])
    def test_it_closes_nothing_and_asks_again(
        self, companion_client, auth_client, seed_user, now, late,
    ):
        """409, said once on the card as it is now, with the question that is true now."""
        row = gas_with(seed_user, late.spent, period=now)
        foot = foot_of(companion_client, row)
        late.change(auth_client, db.session.get(Transaction, row.id))
        before = checking_after(seed_user, now)

        answer = press_yes(companion_client, foot)

        assert answer.status_code == 409
        card = answer.get_data(as_text=True)
        assert card.count(
            "Gas was changed somewhere else after this page was opened, so it was not "
            "closed. This is how it is now."
        ) == 1
        assert _question(card[card.index('<div class="close-envelope'):]) == late.asked_now
        assert checking_after(seed_user, now) == before
        assert payment_of(db.session.get(Transaction, row.id)) is None

    def test_pressed_twice_it_is_closed_once(self, companion_client, seed_user, now):
        """The second press finds it closed: one payment of $80.00, checking as it was."""
        row = gas_with(seed_user, period=now)
        before = checking_after(seed_user, now)
        foot = foot_of(companion_client, row)

        assert press_yes(companion_client, foot).status_code == 200
        press_yes(companion_client, foot)

        assert checking_after(seed_user, now) == before
        assert payment_of(db.session.get(Transaction, row.id)).amount == Decimal("80.00")

    def test_a_press_naming_no_figure_is_refused(self, companion_client, seed_user, now):
        """No page posts one without them: 422, and the envelope stays open."""
        row = gas_with(seed_user, ("57.75",), period=now)

        answer = companion_client.post(f"/transactions/{row.id}/close", data={"card_prefix": "tp"})

        assert answer.status_code == 422
        db.session.expire_all()
        assert (
            db.session.get(Transaction, row.id).status_id
            == ref_cache.status_id(StatusEnum.PROJECTED)
        )

    def test_a_deleted_envelope_is_said_to_be(
        self, companion_client, auth_client, seed_user, now,
    ):
        """The card itself says so, where the grid's cell would say only "Deleted"."""
        row = gas_with(seed_user, period=now)
        foot = foot_of(companion_client, row)
        assert auth_client.delete(f"/transactions/{row.id}").status_code == 200

        answer = press_yes(companion_client, foot)

        assert answer.status_code == 404
        said = answer.get_data(as_text=True)
        assert f'id="card-tp-{row.id}"' in said
        assert "This transaction no longer exists.  Reload the page." in said


class TestWhatCountsInAnotherPaycheck:
    """$57.75 of Gas counts in the next paycheck, and it waits in this one (step#6537)."""

    @pytest.fixture(name="gas")
    def _gas(self, monkeypatch, seed_user, now):
        """The $80.00 Gas with $57.75 bought, which counts a paycheck on."""
        row = gas_with(seed_user, ("57.75",), period=now)
        recorded_money_counts_one_paycheck_on(monkeypatch, seed_user["user"].id)
        return row

    def test_what_closes_is_the_whole_of_it(self, companion_client, seed_user, now, gas):
        """Its card says $22, and closing gives those $22.25 back: never $22.25 more spent."""
        before = checking_after(seed_user, now)
        foot = foot_of(companion_client, gas)
        assert _question(foot) == "Close Gas? The $22.25 left goes back to Checking."

        answer = press_yes(companion_client, foot)

        assert answer.status_code == 200
        assert payment_of(gas) is None
        assert checking_after(seed_user, now) == before + Decimal("22.25")

    def test_where_it_was_bought_it_is_read_and_not_closed(
        self, companion_client, seed_periods_today, now, gas,
    ):
        """The next paycheck's card opens onto the same list, with no close under it."""
        after = seed_periods_today[seed_periods_today.index(now) + 1]
        page = companion_client.get(f"/companion/period/{after.id}").get_data(as_text=True)
        card = page[page.index(f'id="card-tp-{gas.id}"'):]

        assert "$58" in card[:card.index("</li>")]
        assert "$57.75" in card
        assert "close-envelope" not in page and "Mark Paid" not in page


class TestWhatTheClosedCardSays:
    """A closed envelope takes a purchase, one tap away, and says nothing of what it does.

    One added to an envelope closed at a single amount takes that amount's place
    (**ruling#7829**), and the owner asked for no sentence about it (**ruling#7828**).  Until
    step#6239 it took none, and the card said "To add a purchase, press Undo first."
    """

    def test_the_companion_may_add_or_undo(self, companion_client, seed_user, now):
        """Closed by their own press: the link, and the Undo they had."""
        row = gas_with(seed_user, period=now)

        card = press_yes(companion_client, foot_of(companion_client, row)).get_data(as_text=True)

        assert "Add a purchase to it" in card
        assert "Undo, open it again" in card
        assert "press Undo first" not in card

    def test_so_may_the_owner(self, auth_client, seed_user, now):
        """His window has the form a press away, and no sentence of the door's."""
        row = gas_with(seed_user, period=now)
        auth_client.post(f"/transactions/{row.id}/mark-done")

        window = bills_popup(auth_client, row)

        assert "Add a purchase" in window
        assert f'hx-post="/transactions/{row.id}/entries"' in window
        assert "mark it paid again" not in window

    def test_an_amount_that_is_not_theirs_to_undo_has_no_form(
        self, companion_client, seed_user, now,
    ):
        """Closed by its owner at $75.00: the card says whose it is, and offers no purchase."""
        row = gas_with(seed_user, period=now)
        paid(row, amount=Decimal("75.00"))
        db.session.commit()

        page = companion_client.get("/companion/").get_data(as_text=True)

        assert "Add a purchase to it" not in page
        assert f'hx-post="/transactions/{row.id}/entries' not in page
        assert "only the account owner can reopen it" in page

    def test_one_closed_on_its_purchases(self, companion_client, seed_user, now):
        """$57.75 bought, whoever closed it: a purchase added joins what is there."""
        row = gas_with(seed_user, ("57.75",), period=now)

        card = press_yes(companion_client, foot_of(companion_client, row)).get_data(as_text=True)

        assert "Add a purchase to it" in card


class TestWhoIsAsked:
    """The question is the companion's, over an envelope."""

    def test_a_bill_is_marked_paid(self, companion_client, seed_user, now):
        """A bill is paid, not closed: its one button is as it was."""
        row = gas_with(seed_user, period=now, track=False)
        page = companion_client.get("/companion/").get_data(as_text=True)

        assert f'id="card-tp-{row.id}"' in page
        assert "Mark Paid" in page
        assert "close-envelope" not in page

    def test_the_owner_is_not_asked(self, auth_client, seed_user, now):
        """His row says what is spent of it, and closes in the window: the question is theirs."""
        row = gas_with(seed_user, ("57.75",), period=now)
        page = auth_client.get("/grid").get_data(as_text=True)
        card = page[page.index(f'id="{phone_id(row)}"'):]
        card = card[:card.index("</li>")]

        assert auth_client.post(
            f"/transactions/{row.id}/close", data={"plan": "80.00", "spent": "57.75"},
        ).status_code == 404
        assert "$58 / $80" in card
        assert "close-envelope" not in page


class TestTheMoneySetAsideForOneTimeExpenses:
    """Hers to close like any envelope she sees, less what those expenses took (step#6129)."""

    @pytest.fixture(name="unplanned")
    def _unplanned(self, seed_user, now):
        """$350.00 she sees, with an $80.00 order out of it that she does not."""
        item, (row,) = set_aside(seed_user, now)
        item.companion_visible = True
        bought_once(seed_user, now, "Order", "80.00", planned="80.00")
        return row

    def test_it_asks_what_goes_back_and_never_to_record_it_all(
        self, companion_client, seed_user, now, unplanned,
    ):
        """Nothing was bought under it: 350 - 80 = $270.00 goes back to checking."""
        before = checking_after(seed_user, now)
        foot = foot_of(companion_client, unplanned)
        assert _question(foot) == "Close Unplanned? The $270.00 left goes back to Checking."

        answer = press_yes(companion_client, foot)

        assert answer.status_code == 200
        assert payment_of(unplanned) is None
        assert checking_after(seed_user, now) == before + Decimal("270.00")

    def test_an_expense_added_meanwhile_is_not_closed_over(
        self, companion_client, seed_user, now, unplanned,
    ):
        """$100.00 more came out of it after her page opened: it asks again, of $170.00."""
        foot = foot_of(companion_client, unplanned)
        bought_once(seed_user, now, "Tires", "100.00", planned="100.00")

        refused = press_yes(companion_client, foot)

        assert refused.status_code == 409
        assert _question(foot_of(companion_client, unplanned)) == (
            "Close Unplanned? The $170.00 left goes back to Checking."
        )
